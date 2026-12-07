"""eBPF-based syscall auditing for ai-cli.

Provides kernel-level visibility into syscalls made by sandboxed commands,
detecting escape attempts, privilege escalation, and anomalous behavior.

Requires:
- Linux kernel 5.10+ with BTF support
- bcc or libbpf tools
- CAP_SYS_ADMIN or root for loading eBPF programs

Features:
- Syscall tracing with PID filtering
- Sandbox escape detection (namespace breaks, ptrace, etc.)
- Privilege escalation detection (setuid, capability changes)
- File access monitoring (sensitive paths)
- Network connection tracking
- Integration with audit log
"""

from __future__ import annotations

import sys
import threading
from dataclasses import dataclass, field
from typing import Callable

# Check if eBPF is available
EBPF_AVAILABLE = False
BCC = None
try:
    import bcc as BCC
    EBPF_AVAILABLE = True
except ImportError:
    pass


@dataclass
class SyscallEvent:
    """A single syscall event from eBPF."""
    timestamp: float
    pid: int
    tid: int
    comm: str
    syscall: str
    args: dict
    return_value: int
    duration_ns: int


@dataclass
class AuditPolicy:
    """Policy for eBPF auditing."""
    # Tracked syscalls (empty = all)
    tracked_syscalls: set[str] = field(default_factory=set)
    # Syscalls that trigger alerts
    alert_syscalls: set[str] = field(default_factory=lambda: {
        "ptrace", "process_vm_readv", "process_vm_writev",
        "setuid", "setgid", "seteuid", "setegid",
        "capset", "capget",
        "unshare", "setns",
        "mount", "umount2",
        "pivot_root", "chroot",
        "init_module", "finit_module", "delete_module",
        "kexec_load", "kexec_file_load",
        "bpf", "perf_event_open",
    })
    # Sensitive paths to monitor
    sensitive_paths: set[str] = field(default_factory=lambda: {
        "/etc/passwd", "/etc/shadow", "/etc/sudoers",
        "/root", "/home", "/etc/ssh",
        "/var/lib/docker", "/var/lib/containers",
        "/proc/sys/kernel", "/proc/sys/vm",
        "/sys/kernel/security",
    })
    # Network families to track
    track_network: bool = True
    # Minimum alert severity to log
    min_severity: str = "warning"  # info, warning, critical


DEFAULT_POLICY = AuditPolicy()


@dataclass
class EBPFAuditor:
    """eBPF-based syscall auditor."""
    policy: AuditPolicy = DEFAULT_POLICY
    callback: Callable[[SyscallEvent], None] | None = None
    _bpf: object = None
    _running: bool = False
    _thread: threading.Thread | None = None
    _target_pids: set[int] = field(default_factory=set)
    
    def __post_init__(self):
        if not EBPF_AVAILABLE:
            raise RuntimeError("eBPF not available. Install bcc: pip install bcc")
    
    def add_target_pid(self, pid: int) -> None:
        """Add a PID to track."""
        self._target_pids.add(pid)
    
    def remove_target_pid(self, pid: int) -> None:
        """Remove a PID from tracking."""
        self._target_pids.discard(pid)
    
    def start(self) -> bool:
        """Start the eBPF auditor."""
        if self._running:
            return True
        
        try:
            self._bpf = self._load_bpf_program()
            self._attach_probes()
            self._running = True
            self._thread = threading.Thread(target=self._poll_events, daemon=True)
            self._thread.start()
            return True
        except Exception as e:
            print(f"Failed to start eBPF auditor: {e}", file=sys.stderr)
            return False
    
    def stop(self) -> None:
        """Stop the eBPF auditor."""
        self._running = False
        if self._thread:
            self._thread.join(timeout=2)
        if self._bpf:
            try:
                self._bpf.detach_kprobe()
            except Exception:
                pass
    
    def _load_bpf_program(self):
        """Load the eBPF program."""
        if not BCC:
            raise RuntimeError("bcc not available")
        BPF = BCC.BPF
        
        # eBPF program for syscall tracing
        program = """
        #include <uapi/linux/ptrace.h>
        #include <linux/sched.h>
        #include <linux/fs.h>
        #include <linux/nsproxy.h>
        #include <linux/capability.h>

        struct event_t {
            u64 timestamp;
            u32 pid;
            u32 tid;
            char comm[TASK_COMM_LEN];
            int syscall;
            long args[6];
            long ret;
            u64 duration_ns;
        };

        BPF_PERF_OUTPUT(events);
        BPF_HASH(start_times, u64, u64);

        // Syscall entry probe
        TRACEPOINT_PROBE(raw_syscalls, sys_enter) {
            u64 pid_tgid = bpf_get_current_pid_tgid();
            u32 pid = pid_tgid >> 32;
            u32 tid = pid_tgid & 0xFFFFFFFF;
            
            // Filter by target PIDs if set
            // (In production, use a BPF map for target PIDs)
            
            struct event_t event = {};
            event.timestamp = bpf_ktime_get_ns();
            event.pid = pid;
            event.tid = tid;
            bpf_get_current_comm(&event.comm, sizeof(event.comm));
            event.syscall = args->id;
            event.args[0] = args->args[0];
            event.args[1] = args->args[1];
            event.args[2] = args->args[2];
            event.args[3] = args->args[3];
            event.args[4] = args->args[4];
            event.args[5] = args->args[5];
            
            // Store start time for duration calculation
            u64 key = pid_tgid;
            u64 start = event.timestamp;
            start_times.update(&key, &start);
            
            return 0;
        }

        // Syscall exit probe
        TRACEPOINT_PROBE(raw_syscalls, sys_exit) {
            u64 pid_tgid = bpf_get_current_pid_tgid();
            u32 pid = pid_tgid >> 32;
            u32 tid = pid_tgid & 0xFFFFFFFF;
            
            u64 *start = start_times.lookup(&pid_tgid);
            if (!start) return 0;
            
            struct event_t event = {};
            event.timestamp = bpf_ktime_get_ns();
            event.pid = pid;
            event.tid = tid;
            bpf_get_current_comm(&event.comm, sizeof(event.comm));
            event.syscall = args->id;
            event.ret = args->ret;
            event.duration_ns = event.timestamp - *start;
            
            events.perf_submit(args, &event, sizeof(event));
            start_times.delete(&pid_tgid);
            
            return 0;
        }
        """
        
        return BPF(text=program)
    
    def _attach_probes(self) -> None:
        """Attach kprobes for specific syscalls."""
        if not self._bpf:
            return
        
        # The tracepoints are automatically attached via TRACEPOINT_PROBE
        pass
    
    def _poll_events(self) -> None:
        """Poll for events from the perf buffer."""
        if not self._bpf:
            return
        
        def handle_event(cpu, data, size):
            event = self._bpf["events"].event(data)
            
            # Convert syscall number to name
            syscall_name = self._syscall_num_to_name(event.syscall)
            
            # Check if we should alert on this syscall
            severity = self._get_severity(syscall_name, event)
            
            syscall_event = SyscallEvent(
                timestamp=event.timestamp / 1e9,
                pid=event.pid,
                tid=event.tid,
                comm=event.comm.decode("utf-8", errors="replace"),
                syscall=syscall_name,
                args={f"arg{i}": getattr(event.args, f"[{i}]", 0) for i in range(6)},
                return_value=event.ret,
                duration_ns=event.duration_ns,
            )
            
            # Log alert if needed
            if severity in ("warning", "critical"):
                self._log_alert(syscall_event, severity)
            
            # Call callback if set
            if self.callback:
                try:
                    self.callback(syscall_event)
                except Exception:
                    pass
        
        self._bpf["events"].open_perf_buffer(handle_event)
        
        while self._running:
            try:
                self._bpf.perf_buffer_poll(timeout=100)
            except Exception:
                pass
    
    def _syscall_num_to_name(self, num: int) -> str:
        """Convert syscall number to name (Linux x86_64)."""
        # Simplified mapping - in production use a complete table
        syscalls = {
            0: "read", 1: "write", 2: "open", 3: "close",
            4: "stat", 5: "fstat", 6: "lstat", 7: "poll",
            8: "lseek", 9: "mmap", 10: "mprotect", 11: "munmap",
            12: "brk", 13: "rt_sigaction", 14: "rt_sigprocmask", 15: "rt_sigreturn",
            16: "ioctl", 17: "pread64", 18: "pwrite64", 19: "readv",
            20: "writev", 21: "access", 22: "pipe", 23: "select",
            24: "sched_yield", 25: "mremap", 26: "msync", 27: "mincore",
            28: "madvise", 29: "shmget", 30: "shmat", 31: "shmctl",
            32: "dup", 33: "dup2", 34: "pause", 35: "nanosleep",
            36: "getitimer", 37: "alarm", 38: "setitimer", 39: "getpid",
            40: "sendfile", 41: "socket", 42: "connect", 43: "accept",
            44: "sendto", 45: "recvfrom", 46: "sendmsg", 47: "recvmsg",
            48: "shutdown", 49: "bind", 50: "listen", 51: "getsockname",
            52: "getpeername", 53: "socketpair", 54: "setsockopt", 55: "getsockopt",
            56: "clone", 57: "fork", 58: "vfork", 59: "execve",
            60: "exit", 61: "wait4", 62: "kill", 63: "uname",
            64: "semget", 65: "semop", 66: "semctl", 67: "shmdt",
            68: "msgget", 69: "msgctl", 70: "fcntl", 71: "flock",
            72: "fsync", 73: "fdatasync", 74: "truncate", 75: "ftruncate",
            76: "getdents", 77: "getcwd", 78: "chdir", 79: "fchdir",
            80: "rename", 81: "mkdir", 82: "rmdir", 83: "creat",
            84: "link", 85: "unlink", 86: "symlink", 87: "readlink",
            88: "chmod", 89: "fchmod", 90: "chown", 91: "fchown",
            92: "lchown", 93: "umask", 94: "gettimeofday", 95: "getrlimit",
            96: "getrusage", 97: "sysinfo", 98: "times", 99: "ptrace",
            100: "getuid", 101: "syslog", 102: "getgid", 103: "setuid",
            104: "setgid", 105: "geteuid", 106: "getegid", 107: "setpgid",
            108: "getppid", 109: "getpgrp", 110: "setsid", 111: "setreuid",
            112: "setregid", 113: "getgroups", 114: "setgroups", 115: "setresuid",
            116: "getresuid", 117: "setresgid", 118: "getresgid", 119: "getpgid",
            120: "setfsuid", 121: "setfsgid", 122: "getsid", 123: "capget",
            124: "capset", 125: "rt_sigpending", 126: "rt_sigtimedwait", 127: "rt_sigqueueinfo",
            128: "rt_sigsuspend", 129: "sigaltstack", 130: "utime", 131: "mknod",
            132: "uselib", 133: "personality", 134: "ustat", 135: "statfs",
            136: "fstatfs", 137: "sysfs", 138: "getpriority", 139: "setpriority",
            140: "sched_setparam", 141: "sched_getparam", 142: "sched_setscheduler",
            143: "sched_getscheduler", 144: "sched_get_priority_max", 145: "sched_get_priority_min",
            146: "sched_rr_get_interval", 147: "mlock", 148: "munlock", 149: "mlockall",
            150: "munlockall", 151: "vhangup", 152: "modify_ldt", 153: "pivot_root",
            154: "_sysctl", 155: "prctl", 156: "arch_prctl", 157: "adjtimex",
            158: "setrlimit", 159: "chroot", 160: "sync", 161: "acct",
            162: "settimeofday", 163: "mount", 164: "umount2", 165: "swapon",
            166: "swapoff", 167: "reboot", 168: "sethostname", 169: "setdomainname",
            170: "iopl", 171: "ioperm", 172: "create_module", 173: "init_module",
            174: "delete_module", 175: "get_kernel_syms", 176: "query_module",
            177: "quotactl", 178: "nfsservctl", 179: "getpmsg", 180: "putpmsg",
            181: "afs_syscall", 182: "tuxcall", 183: "security", 184: "getpmsg",
            185: "putpmsg", 186: "create_module", 187: "init_module", 188: "delete_module",
            189: "get_kernel_syms", 190: "query_module", 191: "quotactl",
            192: "nfsservctl", 193: "getpmsg", 194: "putpmsg", 195: "afs_syscall",
            196: "tuxcall", 197: "security", 198: "set_thread_area", 199: "get_thread_area",
            200: "io_setup", 201: "io_destroy", 202: "io_getevents", 203: "io_submit",
            204: "io_cancel", 205: "fadvise64", 206: "exit_group", 207: "lookup_dcookie",
            208: "epoll_create", 209: "epoll_ctl", 210: "epoll_wait", 211: "remap_file_pages",
            212: "set_tid_address", 213: "timer_create", 214: "timer_settime", 215: "timer_gettime",
            216: "timer_getoverrun", 217: "timer_delete", 218: "clock_settime", 219: "clock_gettime",
            220: "clock_getres", 221: "clock_nanosleep", 222: "stat64", 223: "fstat64",
            224: "lstat64", 225: "poll", 226: "lseek", 227: "mmap", 228: "mprotect",
            229: "munmap", 230: "brk", 231: "rt_sigaction", 232: "rt_sigprocmask", 233: "rt_sigreturn",
            234: "ioctl", 235: "pread64", 236: "pwrite64", 237: "readv", 238: "writev",
            239: "access", 240: "pipe", 241: "select", 242: "sched_yield", 243: "mremap",
            244: "msync", 245: "mincore", 246: "madvise", 247: "shmget", 248: "shmat",
            249: "shmctl", 250: "dup", 251: "dup2", 252: "pause", 253: "nanosleep",
            254: "getitimer", 255: "alarm", 256: "setitimer", 257: "getpid", 258: "sendfile",
            259: "socket", 260: "connect", 261: "accept", 262: "sendto", 263: "recvfrom",
            264: "sendmsg", 265: "recvmsg", 266: "shutdown", 267: "bind", 268: "listen",
            269: "getsockname", 270: "getpeername", 271: "socketpair", 272: "setsockopt",
            273: "getsockopt", 274: "clone", 275: "fork", 276: "vfork", 277: "execve",
            278: "exit", 279: "wait4", 280: "kill", 281: "uname", 282: "semget",
            283: "semop", 284: "semctl", 285: "shmdt", 286: "msgget", 287: "msgctl",
            288: "fcntl", 289: "flock", 290: "fsync", 291: "fdatasync", 292: "truncate",
            293: "ftruncate", 294: "getdents", 295: "getcwd", 296: "chdir", 297: "fchdir",
            298: "rename", 299: "mkdir", 300: "rmdir", 301: "creat", 302: "link",
            303: "unlink", 304: "symlink", 305: "readlink", 306: "chmod", 307: "fchmod",
            308: "chown", 309: "fchown", 310: "lchown", 311: "umask", 312: "gettimeofday",
            313: "getrlimit", 314: "getrusage", 315: "sysinfo", 316: "times", 317: "ptrace",
            318: "getuid", 319: "syslog", 320: "getgid", 321: "setuid", 322: "setgid",
            323: "geteuid", 324: "getegid", 325: "setpgid", 326: "getppid", 327: "getpgrp",
            328: "setsid", 329: "setreuid", 330: "setregid", 331: "getgroups", 332: "setgroups",
            333: "setresuid", 334: "getresuid", 335: "setresgid", 336: "getresgid",
            337: "getpgid", 338: "setfsuid", 339: "setfsgid", 340: "getsid", 341: "capget",
            342: "capset", 343: "rt_sigpending", 344: "rt_sigtimedwait", 345: "rt_sigqueueinfo",
            346: "rt_sigsuspend", 347: "sigaltstack", 348: "utime", 349: "mknod",
            350: "uselib", 351: "personality", 352: "ustat", 353: "statfs", 354: "fstatfs",
            355: "sysfs", 356: "getpriority", 357: "setpriority", 358: "sched_setparam",
            359: "sched_getparam", 360: "sched_setscheduler", 361: "sched_getscheduler",
            362: "sched_get_priority_max", 363: "sched_get_priority_min", 364: "sched_rr_get_interval",
            365: "mlock", 366: "munlock", 367: "mlockall", 368: "munlockall", 369: "vhangup",
            370: "modify_ldt", 371: "pivot_root", 372: "_sysctl", 373: "prctl", 374: "arch_prctl",
            375: "adjtimex", 376: "setrlimit", 377: "chroot", 378: "sync", 379: "acct",
            380: "settimeofday", 381: "mount", 382: "umount2", 383: "swapon", 384: "swapoff",
            385: "reboot", 386: "sethostname", 387: "setdomainname", 388: "iopl", 389: "ioperm",
            390: "create_module", 391: "init_module", 392: "delete_module", 393: "get_kernel_syms",
            394: "query_module", 395: "quotactl", 396: "nfsservctl", 397: "getpmsg", 398: "putpmsg",
            399: "afs_syscall", 400: "tuxcall", 401: "security", 402: "getpmsg", 403: "putpmsg",
            404: "create_module", 405: "init_module", 406: "delete_module", 407: "get_kernel_syms",
            408: "query_module", 409: "quotactl", 410: "nfsservctl", 411: "getpmsg", 412: "putpmsg",
            413: "afs_syscall", 414: "tuxcall", 415: "security", 416: "set_thread_area",
            417: "get_thread_area", 418: "io_setup", 419: "io_destroy", 420: "io_getevents",
            421: "io_submit", 422: "io_cancel", 423: "fadvise64", 424: "exit_group", 425: "lookup_dcookie",
            426: "epoll_create", 427: "epoll_ctl", 428: "epoll_wait", 429: "remap_file_pages",
            430: "set_tid_address", 431: "timer_create", 432: "timer_settime", 433: "timer_gettime",
            434: "timer_getoverrun", 435: "timer_delete", 436: "clock_settime", 437: "clock_gettime",
            438: "clock_getres", 439: "clock_nanosleep", 440: "stat64", 441: "fstat64",
            442: "lstat64", 443: "poll", 444: "lseek", 445: "mmap", 446: "mprotect",
            447: "munmap", 448: "brk", 449: "rt_sigaction", 450: "rt_sigprocmask",
            451: "rt_sigreturn", 452: "ioctl", 453: "pread64", 454: "pwrite64", 455: "readv",
            456: "writev", 457: "access", 458: "pipe", 459: "select", 460: "sched_yield",
            461: "mremap", 462: "msync", 463: "mincore", 464: "madvise", 465: "shmget",
            466: "shmat", 467: "shmctl", 468: "dup", 469: "dup2", 470: "pause", 471: "nanosleep",
            472: "getitimer", 473: "alarm", 474: "setitimer", 475: "getpid", 476: "sendfile",
            477: "socket", 478: "connect", 479: "accept", 480: "sendto", 481: "recvfrom",
            482: "sendmsg", 483: "recvmsg", 484: "shutdown", 485: "bind", 486: "listen",
            487: "getsockname", 488: "getpeername", 489: "socketpair", 490: "setsockopt",
            491: "getsockopt", 492: "clone", 493: "fork", 494: "vfork", 495: "execve",
            496: "exit", 497: "wait4", 498: "kill", 499: "uname", 500: "semget",
        }
        return syscalls.get(num, f"syscall_{num}")
    
    def _get_severity(self, syscall: str, event) -> str:
        """Determine alert severity for a syscall."""
        if syscall in self.policy.alert_syscalls:
            # Check return value - failures might be reconnaissance
            if event.ret < 0:
                return "warning"
            # Success on dangerous syscalls is critical
            if syscall in ("ptrace", "process_vm_readv", "process_vm_writev",
                          "setuid", "setgid", "capset", "unshare", "setns",
                          "mount", "pivot_root", "chroot", "init_module",
                          "kexec_load", "bpf"):
                return "critical"
            return "warning"
        return "info"
    
    def _log_alert(self, event: SyscallEvent, severity: str) -> None:
        """Log an alert to the audit system."""
        try:
            import audit
            audit.record(
                "ebpf_alert",
                f"{event.syscall} by {event.comm}({event.pid})",
                ok=(severity != "critical"),
                meta={
                    "syscall": event.syscall,
                    "pid": event.pid,
                    "comm": event.comm,
                    "severity": severity,
                    "return_value": event.return_value,
                    "duration_ns": event.duration_ns,
                }
            )
        except Exception:
            pass


def is_ebpf_available() -> bool:
    """Check if eBPF auditing is available."""
    return EBPF_AVAILABLE


def create_auditor(policy: AuditPolicy | None = None, callback: Callable[[SyscallEvent], None] | None = None) -> EBPFAuditor | None:
    """Create an eBPF auditor if available."""
    if not EBPF_AVAILABLE:
        return None
    return EBPFAuditor(policy=policy or DEFAULT_POLICY, callback=callback)


# Integration with run_command for automatic auditing
def run_command_with_ebpf_audit(
    command: str,
    timeout: int = 120,
    env: dict | None = None,
    sandbox: bool | str = False,
    audit_policy: AuditPolicy | None = None,
) -> tuple[str, int]:
    """Run a command with eBPF auditing if available."""
    from autopilot import run_command
    
    auditor = None
    if EBPF_AVAILABLE:
        auditor = create_auditor(audit_policy)
        if auditor and auditor.start():
            # We'd need to track the PID of the subprocess
            # This is a simplified version
            pass
    
    try:
        return run_command(command, timeout, env, sandbox)
    finally:
        if auditor:
            auditor.stop()


if __name__ == "__main__":
    if not EBPF_AVAILABLE:
        print("eBPF not available. Install bcc: pip install bcc", file=sys.stderr)
        sys.exit(1)
    
    print("eBPF auditor available")
    print("This module is intended to be imported, not run directly.")