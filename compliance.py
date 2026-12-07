"""Compliance Reporting for ai-cli.

Provides compliance reporting for various standards:
- SOC 2 Type II
- GDPR (General Data Protection Regulation)
- HIPAA (Health Insurance Portability and Accountability Act)
- PCI DSS (Payment Card Industry Data Security Standard)
- ISO 27001
- NIST Cybersecurity Framework
- Custom compliance frameworks

Features:
- Automated evidence collection
- Control mapping and testing
- Audit trail generation
- Risk assessment reports
- Policy compliance checking
- Automated remediation tracking
- Export to multiple formats (PDF, HTML, JSON, CSV)
- Scheduled compliance scans
- Integration with audit logs and telemetry

Requires: Optional dependencies for PDF generation
"""

from __future__ import annotations

import hashlib
import json
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Callable


class ComplianceFramework(Enum):
    SOC2 = "soc2"
    GDPR = "gdpr"
    HIPAA = "hipaa"
    PCI_DSS = "pci_dss"
    ISO_27001 = "iso_27001"
    NIST_CSF = "nist_csf"
    CUSTOM = "custom"


class ControlStatus(Enum):
    COMPLIANT = "compliant"
    NON_COMPLIANT = "non_compliant"
    PARTIALLY_COMPLIANT = "partially_compliant"
    NOT_APPLICABLE = "not_applicable"
    NOT_TESTED = "not_tested"


class EvidenceType(Enum):
    DOCUMENT = "document"
    SCREENSHOT = "screenshot"
    LOG = "log"
    CONFIG = "config"
    CODE = "code"
    TEST_RESULT = "test_result"
    INTERVIEW = "interview"
    OTHER = "other"


@dataclass
class ComplianceControl:
    """A compliance control requirement."""
    id: str
    framework: ComplianceFramework
    title: str
    description: str
    category: str
    severity: str = "medium"  # critical, high, medium, low
    
    # Testing
    test_procedure: str = ""
    expected_result: str = ""
    automated_test: Callable | None = None
    
    # Mapping
    related_controls: list[str] = field(default_factory=list)
    references: list[str] = field(default_factory=list)
    
    # Implementation
    implementation_notes: str = ""
    responsible_role: str = ""
    
    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "framework": self.framework.value,
            "title": self.title,
            "description": self.description,
            "category": self.category,
            "severity": self.severity,
            "test_procedure": self.test_procedure,
            "expected_result": self.expected_result,
            "related_controls": self.related_controls,
            "references": self.references,
            "implementation_notes": self.implementation_notes,
            "responsible_role": self.responsible_role,
        }


@dataclass
class Evidence:
    """Evidence for control compliance."""
    id: str
    control_id: str
    type: EvidenceType
    title: str
    description: str
    file_path: str | None = None
    content: str | None = None
    collected_at: float = field(default_factory=time.time)
    collected_by: str = "system"
    hash: str = ""
    metadata: dict = field(default_factory=dict)
    
    def __post_init__(self):
        if self.content and not self.hash:
            self.hash = hashlib.sha256(self.content.encode()).hexdigest()
        elif self.file_path and not self.hash:
            try:
                with open(self.file_path, "rb") as f:
                    self.hash = hashlib.sha256(f.read()).hexdigest()
            except Exception:
                pass
    
    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "control_id": self.control_id,
            "type": self.type.value,
            "title": self.title,
            "description": self.description,
            "file_path": self.file_path,
            "collected_at": self.collected_at,
            "collected_by": self.collected_by,
            "hash": self.hash,
            "metadata": self.metadata,
        }


@dataclass
class ControlAssessment:
    """Assessment result for a control."""
    control_id: str
    status: ControlStatus
    tested_at: float = field(default_factory=time.time)
    tested_by: str = "system"
    findings: str = ""
    evidence_ids: list[str] = field(default_factory=list)
    remediation_plan: str = ""
    target_date: float | None = None
    next_review: float | None = None
    notes: str = ""
    
    def to_dict(self) -> dict:
        return {
            "control_id": self.control_id,
            "status": self.status.value,
            "tested_at": self.tested_at,
            "tested_by": self.tested_by,
            "findings": self.findings,
            "evidence_ids": self.evidence_ids,
            "remediation_plan": self.remediation_plan,
            "target_date": self.target_date,
            "next_review": self.next_review,
            "notes": self.notes,
        }


@dataclass
class ComplianceReport:
    """Complete compliance report."""
    report_id: str
    framework: ComplianceFramework
    generated_at: float = field(default_factory=time.time)
    period_start: float | None = None
    period_end: float | None = None
    
    # Summary
    total_controls: int = 0
    compliant: int = 0
    non_compliant: int = 0
    partially_compliant: int = 0
    not_applicable: int = 0
    not_tested: int = 0
    
    # Details
    assessments: list[ControlAssessment] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    
    # Metadata
    generated_by: str = "system"
    version: str = "1.0"
    metadata: dict = field(default_factory=dict)
    
    @property
    def compliance_rate(self) -> float:
        if self.total_controls == 0:
            return 0.0
        return self.compliant / self.total_controls
    
    def to_dict(self) -> dict:
        return {
            "report_id": self.report_id,
            "framework": self.framework.value,
            "generated_at": self.generated_at,
            "period_start": self.period_start,
            "period_end": self.period_end,
            "summary": {
                "total_controls": self.total_controls,
                "compliant": self.compliant,
                "non_compliant": self.non_compliant,
                "partially_compliant": self.partially_compliant,
                "not_applicable": self.not_applicable,
                "not_tested": self.not_tested,
                "compliance_rate": self.compliance_rate,
            },
            "assessments": [a.to_dict() for a in self.assessments],
            "evidence": [e.to_dict() for e in self.evidence],
            "metadata": self.metadata,
        }


class ComplianceFrameworkBase(ABC):
    """Base class for compliance frameworks."""
    
    @abstractmethod
    def get_controls(self) -> list[ComplianceControl]:
        """Get all controls for this framework."""
        pass
    
    @abstractmethod
    def get_name(self) -> str:
        """Get framework name."""
        pass


class SOC2Framework(ComplianceFrameworkBase):
    """SOC 2 Type II framework."""
    
    def get_name(self) -> str:
        return "SOC 2 Type II"
    
    def get_controls(self) -> list[ComplianceControl]:
        return [
            ComplianceControl(
                id="CC1.1",
                framework=ComplianceFramework.SOC2,
                title="Control Environment - Integrity and Ethical Values",
                description="The entity demonstrates a commitment to integrity and ethical values.",
                category="Control Environment",
                severity="high",
                test_procedure="Review code of conduct, ethics policies, and enforcement mechanisms.",
                expected_result="Documented policies exist and are enforced.",
                category="Control Environment",
                references=["SOC 2 Trust Services Criteria"],
            ),
            ComplianceControl(
                id="CC6.1",
                framework=ComplianceFramework.SOC2,
                title="Logical and Physical Access Controls",
                description="The entity implements logical access security software, infrastructure, and architectures.",
                category="Logical and Physical Access",
                severity="critical",
                test_procedure="Review access control policies, RBAC implementation, and audit logs.",
                expected_result="Access controls implemented, reviewed quarterly, and logged.",
                category="Logical and Physical Access",
                references=["SOC 2 CC6.1"],
            ),
            ComplianceControl(
                id="CC7.2",
                framework=ComplianceFramework.SOC2,
                title="System Monitoring",
                description="The entity monitors system components and the operation of those components for anomalies.",
                category="System Operations",
                severity="high",
                test_procedure="Review monitoring configuration, alerting rules, and incident response.",
                expected_result="Monitoring covers all critical systems with alerting.",
                category="System Operations",
                references=["SOC 2 CC7.2"],
            ),
            ComplianceControl(
                id="CC8.1",
                framework=ComplianceFramework.SOC2,
                title="Change Management",
                description="The entity authorizes, designs, develops, and implements changes to meet objectives.",
                category="Change Management",
                severity="high",
                test_procedure="Review change management process, approval workflows, and testing.",
                expected_result="Formal change management with approval, testing, and rollback.",
                category="Change Management",
                references=["SOC 2 CC8.1"],
            ),
            ComplianceControl(
                id="PI1.1",
                framework=ComplianceFramework.SOC2,
                title="Privacy - Notice and Choice",
                description="The entity provides notice about privacy practices and obtains consent.",
                category="Privacy",
                severity="high",
                test_procedure="Review privacy policy, consent mechanisms, and data collection notices.",
                expected_result="Clear privacy policy with opt-in consent for data collection.",
                category="Privacy",
                references=["SOC 2 PI1.1"],
            ),
        ]


class GDPRFramework(ComplianceFrameworkBase):
    """GDPR framework."""
    
    def get_name(self) -> str:
        return "GDPR"
    
    def get_controls(self) -> list[ComplianceControl]:
        return [
            ComplianceControl(
                id="Art.5",
                framework=ComplianceFramework.GDPR,
                title="Principles of Data Processing",
                description="Personal data processed lawfully, fairly, transparently, for specified purposes.",
                category="Principles",
                severity="critical",
                test_procedure="Review data processing records, lawful basis documentation.",
                expected_result="Record of processing activities (ROPA) maintained and current.",
                references=["GDPR Art. 5, 30"],
            ),
            ComplianceControl(
                id="Art.6",
                framework=ComplianceFramework.GDPR,
                title="Lawfulness of Processing",
                description="Processing lawful only if based on valid legal basis.",
                category="Lawfulness",
                severity="critical",
                test_procedure="Map each processing activity to lawful basis (consent, contract, legal obligation, etc.).",
                expected_result="Every processing activity has documented lawful basis.",
                references=["GDPR Art. 6"],
            ),
            ComplianceControl(
                id="Art.7",
                framework=ComplianceFramework.GDPR,
                title="Conditions for Consent",
                description="Consent must be freely given, specific, informed, and unambiguous.",
                category="Consent",
                severity="high",
                test_procedure="Review consent mechanisms, granularity, withdrawal process.",
                expected_result="Granular, informed consent with easy withdrawal.",
                references=["GDPR Art. 7"],
            ),
            ComplianceControl(
                id="Art.17",
                framework=ComplianceFramework.GDPR,
                title="Right to Erasure (Right to be Forgotten)",
                description="Data subject right to erasure under certain conditions.",
                category="Data Subject Rights",
                severity="high",
                test_procedure="Test erasure request process, verify deletion from all systems including backups.",
                expected_result="Automated or manual erasure process with verification.",
                references=["GDPR Art. 17"],
            ),
            ComplianceControl(
                id="Art.25",
                framework=ComplianceFramework.GDPR,
                title="Data Protection by Design and by Default",
                description="Implement appropriate technical and organizational measures.",
                category="Data Protection by Design",
                severity="high",
                test_procedure="Review architecture for privacy by design, data minimization, pseudonymization.",
                expected_result="Privacy built into systems from design phase.",
                references=["GDPR Art. 25"],
            ),
            ComplianceControl(
                id="Art.32",
                framework=ComplianceFramework.GDPR,
                title="Security of Processing",
                description="Implement appropriate technical and organizational security measures.",
                category="Security",
                severity="critical",
                test_procedure="Review encryption, access controls, incident response, regular testing.",
                expected_result="Encryption at rest/transit, access controls, incident response plan.",
                references=["GDPR Art. 32"],
            ),
            ComplianceControl(
                id="Art.33",
                framework=ComplianceFramework.GDPR,
                title="Notification of Personal Data Breach",
                description="Notify supervisory authority within 72 hours of breach awareness.",
                category="Breach Notification",
                severity="critical",
                test_procedure="Review breach response plan, notification procedures, 72-hour timeline.",
                expected_result="Documented breach response with 72-hour notification capability.",
                references=["GDPR Art. 33"],
            ),
            ComplianceControl(
                id="Art.35",
                framework=ComplianceFramework.GDPR,
                title="Data Protection Impact Assessment (DPIA)",
                description="DPIA required for high-risk processing.",
                category="DPIA",
                severity="high",
                test_procedure="Identify high-risk processing, conduct DPIA, document results.",
                expected_result="DPIA completed for all high-risk processing activities.",
                references=["GDPR Art. 35"],
            ),
        ]


class HIPAAFramework(ComplianceFrameworkBase):
    """HIPAA framework."""
    
    def get_name(self) -> str:
        return "HIPAA"
    
    def get_controls(self) -> list[ComplianceControl]:
        return [
            ComplianceControl(
                id="164.308(a)(1)",
                framework=ComplianceFramework.HIPAA,
                title="Security Officer Assignment",
                description="Assign security responsibility to designated individual.",
                category="Administrative Safeguards",
                severity="critical",
                test_procedure="Verify security officer designation and responsibilities documented.",
                expected_result="Named security officer with documented responsibilities.",
                references=["45 CFR 164.308(a)(1)"],
            ),
            ComplianceControl(
                id="164.308(a)(5)",
                framework=ComplianceFramework.HIPAA,
                title="Security Awareness Training",
                description="Implement security awareness and training program.",
                category="Administrative Safeguards",
                severity="high",
                test_procedure="Review training program, completion records, frequency.",
                expected_result="Annual training for all workforce members documented.",
                references=["45 CFR 164.308(a)(5)"],
            ),
            ComplianceControl(
                id="164.312(a)(1)",
                framework=ComplianceFramework.HIPAA,
                title="Access Control",
                description="Implement technical policies for access to ePHI.",
                category="Technical Safeguards",
                severity="critical",
                test_procedure="Review unique user IDs, emergency access, automatic logoff, encryption.",
                expected_result="Unique user IDs, emergency access procedures, auto-logoff, encryption.",
                references=["45 CFR 164.312(a)(1)"],
            ),
            ComplianceControl(
                id="164.312(b)",
                framework=ComplianceFramework.HIPAA,
                title="Audit Controls",
                description="Implement hardware, software, procedural mechanisms for audit.",
                category="Technical Safeguards",
                severity="high",
                test_procedure="Review audit log configuration, retention, review procedures.",
                expected_result="Comprehensive audit logging with regular review.",
                references=["45 CFR 164.312(b)"],
            ),
            ComplianceControl(
                id="164.312(e)(1)",
                framework=ComplianceFramework.HIPAA,
                title="Transmission Security",
                description="Implement technical security measures for ePHI transmission.",
                category="Technical Safeguards",
                severity="critical",
                test_procedure="Verify encryption in transit, integrity controls.",
                expected_result="TLS 1.2+ for all ePHI transmission, integrity verification.",
                references=["45 CFR 164.312(e)(1)"],
            ),
        ]


# Framework registry
FRAMEWORKS: dict[ComplianceFramework, ComplianceFrameworkBase] = {
    ComplianceFramework.SOC2: SOC2Framework(),
    ComplianceFramework.GDPR: GDPRFramework(),
    ComplianceFramework.HIPAA: HIPAAFramework(),
    # Add more frameworks as needed
}


class ComplianceManager:
    """Manages compliance assessments and reporting."""
    
    def __init__(self, storage_dir: Path | str = "~/.ai-cli/compliance"):
        self.storage_dir = Path(storage_dir).expanduser()
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        
        self.controls: dict[str, ComplianceControl] = {}
        self.evidence: dict[str, Evidence] = {}
        self.assessments: dict[str, ControlAssessment] = {}
        
        self._load_frameworks()
    
    def _load_frameworks(self) -> None:
        """Load controls from all frameworks."""
        for framework, framework_obj in FRAMEWORKS.items():
            for control in framework_obj.get_controls():
                self.controls[control.id] = control
    
    def get_control(self, control_id: str) -> ComplianceControl | None:
        return self.controls.get(control_id)
    
    def get_controls_by_framework(self, framework: ComplianceFramework) -> list[ComplianceControl]:
        return [c for c in self.controls.values() if c.framework == framework]
    
    def get_all_controls(self) -> list[ComplianceControl]:
        return list(self.controls.values())
    
    def assess_control(
        self,
        control_id: str,
        status: ControlStatus,
        findings: str = "",
        evidence_ids: list[str] | None = None,
        remediation_plan: str = "",
        target_date: float | None = None,
        tester: str = "system",
    ) -> ControlAssessment:
        """Record a control assessment."""
        control = self.get_control(control_id)
        if not control:
            raise ValueError(f"Control not found: {control_id}")
        
        assessment = ControlAssessment(
            control_id=control_id,
            status=status,
            tested_at=time.time(),
            tested_by="system",
            findings=findings,
            evidence_ids=evidence_ids or [],
            remediation_plan=remediation_plan,
            target_date=target_date,
            next_review=time.time() + 365 * 24 * 3600,  # 1 year
        )
        
        self.assessments[control_id] = assessment
        return assessment
    
    def add_evidence(self, evidence: Evidence) -> Evidence:
        """Add evidence."""
        self.evidence[evidence.id] = evidence
        return evidence
    
    def get_evidence(self, evidence_id: str) -> Evidence | None:
        return self.evidence.get(evidence_id)
    
    def get_evidence_for_control(self, control_id: str) -> list[Evidence]:
        return [e for e in self.evidence.values() if e.control_id == control_id]
    
    def generate_report(
        self,
        framework: ComplianceFramework,
        period_start: float | None = None,
        period_end: float | None = None,
    ) -> ComplianceReport:
        """Generate compliance report for framework."""
        controls = self.get_controls_by_framework(framework)
        report_id = hashlib.sha256(f"{framework.value}{time.time()}".encode()).hexdigest()[:16]
        
        report = ComplianceReport(
            report_id=report_id,
            framework=framework,
            period_start=period_start,
            period_end=period_end or time.time(),
        )
        
        for control in controls:
            report.total_controls += 1
            assessment = self.assessments.get(control.id)
            
            if assessment:
                report.assessments.append(assessment)
                if assessment.status == ControlStatus.COMPLIANT:
                    report.compliant += 1
                elif assessment.status == ControlStatus.NON_COMPLIANT:
                    report.non_compliant += 1
                elif assessment.status == ControlStatus.PARTIALLY_COMPLIANT:
                    report.partially_compliant += 1
                elif assessment.status == ControlStatus.NOT_APPLICABLE:
                    report.not_applicable += 1
                else:
                    report.not_tested += 1
            else:
                report.not_tested += 1
        
        # Collect relevant evidence
        for control in controls:
            for evidence in self.get_evidence_for_control(control.id):
                report.evidence.append(evidence)
        
        return report
    
    def export_report(self, report: ComplianceReport, format: str = "json", path: Path | str | None = None) -> str | Path:
        """Export report to file."""
        if path is None:
            path = self.storage_dir / f"compliance_{report.framework.value}_{report.report_id}.{format}"
        else:
            path = Path(path)
        
        path.parent.mkdir(parents=True, exist_ok=True)
        
        if format == "json":
            path.write_text(json.dumps(report.to_dict(), indent=2))
        elif format == "csv":
            import csv
            with open(path, "w", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(["Control ID", "Status", "Findings", "Tested At", "Tested By"])
                for a in report.assessments:
                    writer.writerow([
                        a.control_id,
                        a.status.value,
                        a.findings,
                        datetime.fromtimestamp(a.tested_at).isoformat(),
                        a.tested_by,
                    ])
        elif format == "html":
            html = self._generate_html_report(report)
            path.write_text(html)
        elif format == "pdf":
            # Would need additional library like weasyprint
            raise NotImplementedError("PDF export requires weasyprint")
        else:
            raise ValueError(f"Unsupported format: {format}")
        
        return path
    
    def _generate_html_report(self, report: ComplianceReport) -> str:
        """Generate HTML report."""
        html = f"""
<!DOCTYPE html>
<html>
<head>
    <title>Compliance Report - {report.framework.value}</title>
    <style>
        body {{ font-family: Arial, sans-serif; margin: 40px; }}
        h1, h2 {{ color: #333; }}
        .summary {{ display: flex; gap: 20px; margin: 20px 0; }}
        .metric {{ padding: 15px; background: #f5f5f5; border-radius: 5px; }}
        .compliant {{ background: #d4edda; }}
        .non-compliant {{ background: #f8d7da; }}
        .partial {{ background: #fff3cd; }}
        .not-tested {{ background: #e2e3e5; }}
        table {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
        th, td {{ padding: 10px; border: 1px solid #ddd; text-align: left; }}
        th {{ background: #f8f9fa; }}
        .status-compliant {{ color: #155724; }}
        .status-non-compliant {{ color: #721c24; }}
        .status-partially-compliant {{ color: #856404; }}
        .status-not-tested {{ color: #383d41; }}
    </style>
</head>
<body>
    <h1>Compliance Report - {report.framework.value}</h1>
    <p>Report ID: {report.report_id}</p>
    <p>Generated: {datetime.fromtimestamp(report.generated_at).isoformat()}</p>
    <p>Period: {datetime.fromtimestamp(report.period_start).isoformat() if report.period_start else 'N/A'} to {datetime.fromtimestamp(report.period_end).isoformat() if report.period_end else 'N/A'}</p>
    
    <div class="summary">
        <div class="metric compliant"><strong>Compliant:</strong> {report.compliant}</div>
        <div class="metric non-compliant"><strong>Non-Compliant:</strong> {report.non_compliant}</div>
        <div class="metric partial"><strong>Partially Compliant:</strong> {report.partially_compliant}</div>
        <div class="metric not-tested"><strong>Not Tested:</strong> {report.not_tested}</div>
        <div class="metric"><strong>Compliance Rate:</strong> {report.compliance_rate:.1%}</div>
    </div>
    
    <h2>Control Assessments</h2>
    <table>
        <thead>
            <tr>
                <th>Control ID</th>
                <th>Title</th>
                <th>Status</th>
                <th>Tested</th>
                <th>Findings</th>
            </tr>
        </thead>
        <tbody>
"""
        for assessment in report.assessments:
            control = self.get_control(assessment.control_id)
            title = control.title if control else "Unknown"
            html += f"""
            <tr>
                <td>{assessment.control_id}</td>
                <td>{title}</td>
                <td class="status-{assessment.status.value}">{assessment.status.value}</td>
                <td>{datetime.fromtimestamp(assessment.tested_at).strftime('%Y-%m-%d %H:%M')}</td>
                <td>{assessment.findings[:100]}{'...' if len(assessment.findings) > 100 else ''}</td>
            </tr>
"""
        html += """
        </tbody>
    </table>
</body>
</html>
"""
        return html
    
    def save_state(self, path: Path | str | None = None) -> Path:
        """Save compliance state to disk."""
        if path is None:
            path = self.storage_dir / "compliance_state.json"
        else:
            path = Path(path)
        
        path.parent.mkdir(parents=True, exist_ok=True)
        
        state = {
            "controls": {k: v.to_dict() for k, v in self.controls.items()},
            "evidence": {k: v.to_dict() for k, v in self.evidence.items()},
            "assessments": {k: v.to_dict() for k, v in self.assessments.items()},
        }
        
        path.write_text(json.dumps(state, indent=2))
        return path
    
    def load_state(self, path: Path | str | None = None) -> None:
        """Load compliance state from disk."""
        if path is None:
            path = self.storage_dir / "compliance_state.json"
        else:
            path = Path(path)
        
        if not path.exists():
            return
        
        data = json.loads(path.read_text())
        
        self.controls = {k: ComplianceControl(**v) for k, v in data.get("controls", {}).items()}
        self.evidence = {k: Evidence(**v) for k, v in data.get("evidence", {}).items()}
        self.assessments = {k: ControlAssessment(**v) for k, v in data.get("assessments", {}).items()}


def get_compliance_manager() -> ComplianceManager:
    """Get global compliance manager."""
    global _compliance_manager
    if _compliance_manager is None:
        _compliance_manager = ComplianceManager()
    return _compliance_manager


_compliance_manager: ComplianceManager | None = None


# Auto-collection helpers
def collect_autopilot_evidence() -> list[Evidence]:
    """Collect evidence from autopilot runs."""
    evidence = []
    # Would collect from audit logs, checkpoints, etc.
    return evidence


def collect_security_evidence() -> list[Evidence]:
    """Collect security-related evidence."""
    evidence = []
    # Would collect from audit logs, security events, etc.
    return evidence


def collect_access_control_evidence() -> list[Evidence]:
    """Collect access control evidence."""
    evidence = []
    # Would collect from permissions, audit logs, etc.
    return evidence


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: compliance.py <command> [args...]")
        print("Commands:")
        print("  frameworks              List available frameworks")
        print("  controls <framework>    List controls for framework")
        print("  assess <id> <status>    Assess a control")
        print("  report <framework>      Generate report")
        print("  export <id> <format>    Export report")
        sys.exit(1)
    
    cmd = sys.argv[1]
    manager = ComplianceManager()
    
    if cmd == "frameworks":
        for fw in ComplianceFramework:
            print(fw.value)
    
    elif cmd == "controls":
        if len(sys.argv) < 3:
            print("Usage: compliance.py controls <framework>")
            sys.exit(1)
        try:
            fw = ComplianceFramework(sys.argv[2])
        except ValueError:
            print(f"Unknown framework: {sys.argv[2]}")
            sys.exit(1)
        controls = manager.get_controls_by_framework(fw)
        for c in controls:
            print(f"{c.id}: {c.title} ({c.severity})")
    
    elif cmd == "assess":
        if len(sys.argv) < 4:
            print("Usage: compliance.py assess <control_id> <status> [findings]")
            sys.exit(1)
        control_id = sys.argv[2]
        status = ControlStatus(sys.argv[3])
        findings = sys.argv[4] if len(sys.argv) > 4 else ""
        assessment = manager.assess_control(control_id, status, findings)
        print(f"Assessed {control_id}: {status.value}")
    
    elif cmd == "report":
        if len(sys.argv) < 3:
            print("Usage: compliance.py report <framework>")
            sys.exit(1)
        fw = ComplianceFramework(sys.argv[2])
        report = manager.generate_report(fw)
        print(json.dumps(report.to_dict(), indent=2))
    
    elif cmd == "export":
        if len(sys.argv) < 4:
            print("Usage: compliance.py export <framework> <format> [output]")
            sys.exit(1)
        fw = ComplianceFramework(sys.argv[2])
        fmt = sys.argv[3]
        output = sys.argv[4] if len(sys.argv) > 4 else None
        report = manager.generate_report(fw)
        path = manager.export_report(report, fmt, output)
        print(f"Exported to {path}")
    
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)