"""Explain terminal qualification without converting diagnostics into admission."""
from pathlib import Path

from .contracts import BenchmarkUtility, DisputeReview, PanelDiagnostics, QualificationDiagnostic
from .storage import read_record


def qualification_diagnostics(directory: Path, panels: tuple[PanelDiagnostics, ...],
                              disputes: tuple[DisputeReview, ...], *, threshold: int,
                              needs_proposition: bool, utility: BenchmarkUtility | None,
                              qualification_failure: str | None,
                              objective_completed: bool) -> tuple[QualificationDiagnostic, ...]:
    attempts = directory / 'attempts'
    findings = []

    def add(category, detail, *, revision=None, source_id=None, seat=None, receipt=None):
        findings.append(QualificationDiagnostic(category=category, detail=detail, revision=revision,
                                                 source_id=source_id, seat=seat, receipt=receipt))

    reflection = sorted(attempts.glob('r0-reflect-*.decision.json'))
    if reflection:
        retained = next((p for p in reversed(reflection) if 'findings' in read_record(p)), None)
        if retained:
            for entry in read_record(retained)['findings']:
                disposition = entry['disposition']
                if disposition is None or disposition['status'] == 'deferred':
                    reason = entry['finding']['reason']
                    status = f"Deferred suspected defect: {reason} ({disposition['reason']})" if disposition else reason
                    add('documentary_defect', status, source_id=entry['finding']['source_id'],
                        revision=0, receipt=retained.name)

    for panel in panels:
        prefix = f'r{panel.revision}'
        valid = sum(status == 'valid' for status in panel.seats.values())
        for seat, status in panel.seats.items():
            if status == 'valid':
                continue
            stem = f'{prefix}-review-{seat}'
            receipt = next((path for path in (attempts / f'{stem}.terminal.json', attempts / f'{stem}.result.json')
                            if path.exists()), None)
            detail = None
            if receipt is not None:
                record = read_record(receipt)
                detail = record.get('terminal') or record.get('failure') or (record.get('response') or {}).get('output_error')
            add('reviewer_execution', detail or f'Reviewer submission was {status.replace("_", " ")}.',
                revision=panel.revision, seat=seat, receipt=receipt.name if receipt is not None else None)
        adjudicated = attempts / f'{prefix}-adjudication.qualification.json'
        if valid < threshold or (needs_proposition and adjudicated.exists()
                                 and not read_record(adjudicated)['majority_propositions']):
            add('insufficient_quorum',
                f'{valid} valid seats fell short of the required threshold of {threshold}.' if valid < threshold
                else 'The eligible review panel supported no proposition with the required quorum.',
                revision=panel.revision)
        if not adjudicated.exists():
            started = next(iter(sorted(attempts.glob(f'{prefix}-adjudicate*.start.json'))), None)
            if started is None:
                started = next(iter(sorted(attempts.glob(f'{prefix}-search*.start.json'))), None)
            panel_detail = qualification_failure or 'See the reviewer seat diagnostics.'
            detail = (f'The required reviewer panel did not complete. {panel_detail}'
                      if valid < len(panel.seats) and started is None
                      else 'The authorized adjudication path produced no validated reference.')
            add('adjudication_unavailable', detail, revision=panel.revision,
                receipt=started.name if started is not None else None)

    for dispute in disputes:
        path = f'disputes-{dispute.revision}.json'
        decision = dispute.assessment
        if decision.defective_source:
            add('documentary_defect', decision.defect or decision.reason, source_id=decision.defective_source,
                revision=dispute.revision, receipt=path)
        for row in decision.dispositions:
            if row.decision == 'unresolved':
                add('scientific_disagreement', row.reason, revision=dispute.revision, receipt=path)
    if utility:
        for aspect in ('documentary_realism', 'natural_evidence', 'ontology_fit', 'history_independence',
                       'portfolio_contribution'):
            if getattr(utility, aspect) == 'concern':
                add('utility_limitation', f'{aspect.replace("_", " ")}: {utility.rationale}')
    elif panels and not objective_completed:
        invalid = sorted(attempts.glob('r*-utility-failure.json'))
        dispatched = sorted(attempts.glob('r*-utility.start.json'))
        if invalid:
            add('utility_limitation', read_record(invalid[-1])['reason'], receipt=invalid[-1].name)
        elif dispatched:
            add('utility_limitation', 'The utility stage did not produce a validated assessment.',
                receipt=dispatched[-1].name)
    return tuple(findings)
