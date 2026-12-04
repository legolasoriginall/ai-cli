"""CLI interface for the TaskTracker."""
import sys
from task_tracker import TaskTracker

def main():
    tt = TaskTracker()
    if len(sys.argv) < 2:
        print("Usage: python hello.py <command> [args]")
        print("Commands: list, add <description>, complete <id>, delete <id>")
        return
    
    command = sys.argv[1]
    
    if command == "list":
        tasks = tt.get_tasks()
        if not tasks:
            print("No tasks found.")
        for tid, desc, status in tasks:
            print(f"[{status}] {tid}: {desc}")
    
    elif command == "add":
        if len(sys.argv) < 3:
            print("Usage: python hello.py add <description>")
            return
        tid = tt.add_task(sys.argv[2])
        print(f'Task added with ID: {tid}')
    
    elif command == "complete":
        if len(sys.argv) < 3:
            print("Usage: python hello.py complete <id>")
            return
        result = tt.complete_task(int(sys.argv[2]))
        print(f'Task {"completed" if result else "not found"}')
    
    elif command == "delete":
        if len(sys.argv) < 3:
            print("Usage: python hello.py delete <id>")
            return
        result = tt.delete_task(int(sys.argv[2]))
        print(f'Task {"deleted" if result else "not found"}')
    
    else:
        print(f"Unknown command: {command}")
        print("Commands: list, add <description>, complete <id>, delete <id>")

if __name__ == "__main__":
    main()
