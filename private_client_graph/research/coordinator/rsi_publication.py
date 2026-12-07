"""Project verified RSI records into private application-repository publications."""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from decimal import Decimal
from html import escape
import json
from pathlib import Path
import re
import subprocess

from private_client_graph.research.benchmark_v5.fixed_development import FixedDevelopmentCase
from private_client_graph.research.benchmark_v5.protected_rsi import read_rsi_publication
from private_client_graph.research.benchmark_v5.snapshot import load_cases, verify_snapshot
from private_client_graph.research.benchmark_v5.storage import read_record
from private_client_graph.research.live_accounting import read_task
from private_client_graph.research.provider_funding import WalletPolicy, funding_status
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.rsi.deepseek_relay import response_usage
from private_client_graph.rsi.git_store import git
from private_client_graph.rsi.live_authority import allowance

from .rsi_campaign_turn import research_turn_path
from .rsi_rounds import job_key

_STARTER = '7268b5597bca2fb100d570588683e17edb18b69b'
_ENRICHED_STARTER = '180715d39eaeb54dc436aac6ede8b6bebaa096d4'
_AGENTIC_STARTER = '909906f86fabd65eabf9c6fd9d171240e43b80a1'
_DEVELOPMENT_STARTER = 'c51ca9e0fea298d3a111d17ab536be97cde65a03'
_HACKATHON = '718b66243a584b9af931bc4846e289cab2a708ae'
_DESTINATIONS = {
    _STARTER: 'alistairkung/private-client-graph-starter',
    _ENRICHED_STARTER: 'alistairkung/private-client-graph-starter',
    _AGENTIC_STARTER: 'alistairkung/private-client-graph-starter',
    _DEVELOPMENT_STARTER: 'alistairkung/private-client-graph-starter',
    _HACKATHON: 'alistairkung/private-client-graph-rsi',
}
_PROTECTED_ID = re.compile(r'(?<![0-9a-f])[0-9a-f]{32,64}(?![0-9a-f])', re.IGNORECASE)
_CASE_REFERENCE = re.compile(r'\b(?:case-)?v4_[a-z0-9_]+\b', re.IGNORECASE)
_CASE_ROWS = re.compile(r'''["'](?:case_id|missing_edges|proof_gaps)["']\s*:|["']cases["']\s*:\s*[\[(]\s*[{]''')
_SENSITIVE = re.compile(
    r'(?i)(?:https?://|/Users/|/home/|https?%3a|AKIA[A-Z0-9]{16}|github_pat_|gh[pousr]_|'
    r'-----BEGIN [A-Z ]*PRIVATE KEY-----|\bsk-[a-z0-9_-]{12,}|\bBearer\s+[a-z0-9_.-]{12,})')
_MODEL_COMPLETION_ENDPOINT = re.compile(
    r"""https://(?:model\.invalid|api\.deepseek\.com)/chat/completions(?=$|[\s"'\x60])""")
_METRICS = ('graph_f1', 'evidence_adjusted_f1', 'proof_completion')
_MEASUREMENT_LABELS = {
    'awaiting_fidelity_review': 'Awaiting fidelity review',
    'exploratory': 'Exploratory observation',
    'faithful': 'Faithful scientific experiment',
}
_KEY = re.compile(r'[a-z0-9][a-z0-9_-]{0,63}')
_SHA = re.compile(r'[0-9a-f]{40}')


@dataclass(frozen=True)
class Publication:
    repository: str
    application: Path
    starting_commit: str
    head: str
    base: str
    candidate: str
    comparator: str
    title: str
    body: str
    marker: str
    round_id: str = ''
    disclosure_digest: str | None = None
    parent: str = ''
    attempt_id: str = ''
    ancestry_disclosures: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Campaign:
    root: Path
    journal: Path
    digest: str
    revision: str
    policy: dict
    repository: str
    application: Path
    admissions: dict[str, dict]
    wallet: WalletPolicy | None
    attempt_jobs: tuple[str, ...] = ()

    def publication_events(self) -> tuple[Path, ...]:
        # Native result.json is the durable request. Review and decisions are later updates.
        patterns = ('rounds/*/result.json', 'rounds/*/closed.json', 'rounds/*/*review.json',
                    'rounds/*/campaign-admission.json',
                    'campaign/*/result.json', 'promotions/*.json', 'terminal.json')
        return tuple(sorted(path for pattern in patterns for path in self.journal.glob(pattern)))

    @classmethod
    def capture(cls, root: Path) -> 'Campaign':
        """Capture immutable attempt identities before replay to avoid inconsistent live reads."""
        journal = Path(read_task(root)['ledger']) / 'coordinator'
        grant = read_record(journal / 'grant.json')
        if value_digest(grant['plan']) != grant['digest']:
            raise ValueError('The retained campaign grant does not match its seal')
        policy = grant['plan']['spec']['rsi_study']
        if Path(policy['live']['campaign']['root']) != root or policy.get('fixture'):
            raise ValueError('Publish only an owner-authorized, real RSI campaign root')
        destination = _DESTINATIONS.get(policy['baseline'])
        if destination is None or (policy['baseline'] in (_STARTER, _ENRICHED_STARTER, _AGENTIC_STARTER, _DEVELOPMENT_STARTER)
                                    and policy.get('starting_architecture') != 'owner-sealed-v1'):
            raise ValueError('No private publication repository is authorized for this starting architecture')
        admissions = {file.parent.name: read_record(file)
                      for file in (journal / 'rounds').glob('*/campaign-admission.json')}
        attempt_jobs = tuple(sorted(path.parent.name for path in journal.glob('rsi-live-implementation*/grant.json')))
        return cls(root, journal, grant['digest'], grant['plan']['revision'], policy,
                   destination, Path(policy['repository']), admissions,
                   WalletPolicy.model_validate(wallet) if (wallet := grant['plan']['spec'].get('rolling_funding')) else None,
                   attempt_jobs)


class PublicationPrivacy:
    """Exclude per-Case records and guard text and Git objects against private roster matches."""

    def __init__(self, cases: Iterable[FixedDevelopmentCase]):
        self.names: set[str] = set()
        self.passages: set[str] = set()
        self.exact: set[str] = set()
        for case in cases:
            for edge in case.reference.graph_edges:
                self.names.update(name for name in (edge[0], edge[2]) if len(name) >= 3)
            for source in case.reference.sources:
                self.exact.add(_normalize(source.title))
                self.passages.update(_windows(_normalize(source.text).split()))
                self.exact.update(_normalize(sentence) for sentence in re.split(r'[.\n!?]+', source.text)
                                  if len(sentence.split()) >= 3)
            for proof in case.reference.proofs:
                for alternative in proof.alternatives:
                    self.exact.update(_normalize(member.quote) for member in alternative.members)
        self.exact = {passage for passage in self.exact if len(passage) >= 12}
        self._endpoints = re.compile(r'(?<!\w)(?:' +
                                    '|'.join(re.escape(name) for name in sorted(self.names, key=lambda name: (-len(name), name))) +
                                    r')(?!\w)', re.IGNORECASE) if self.names else None

    def text(self, value: str) -> str:
        if len(value) > 24_000 or _SENSITIVE.search(_without_model_completion_endpoints(value)):
            raise ValueError('Publication text requires private owner review')
        self._check_source(value)
        value = _PROTECTED_ID.sub('[sealed reference]', _CASE_REFERENCE.sub('[development Case]', value))
        if self._endpoints:
            value = self._endpoints.sub('[benchmark entity]', value)
        self.check(value, code=False)
        # Render model-authored text as inert Markdown prose. Suppress GitHub mentions.
        return escape(value).replace('@', '&#64;').replace('![', '&#33;[')

    def optional_text(self, value: str) -> str:
        try:
            return self.text(value)
        except ValueError:
            return '[Details withheld by the publication disclosure check.]'

    def check(self, value: str, *, code: bool = True) -> None:
        if ((code and (_CASE_REFERENCE.search(value) or _PROTECTED_ID.search(value) or
                       self._endpoints and self._endpoints.search(value))) or _SENSITIVE.search(
                           _without_model_completion_endpoints(value))):
            raise ValueError('Publication content requires private owner review')
        self._check_source(value)

    def _check_source(self, value: str) -> None:
        normalized = _normalize(value)
        if self.passages.intersection(_windows(normalized.split())) or any(
                f' {passage} ' in f' {normalized} ' for passage in self.exact):
            raise ValueError('Publication content overlaps private Source material')

    def commit(self, repo: Path, parent: str, candidate: str) -> bool:
        if git(repo, 'rev-list', '--parents', '-n', '1', candidate).decode().split() != [candidate, parent]:
            raise ValueError('Publication candidate has a different sealed parent')
        changes = git(repo, 'diff-tree', '--no-commit-id', '--no-renames', '--name-status', '-r', '-z',
                       parent, candidate, '--').decode().split('\0')
        message = git(repo, 'show', '-s', '--format=%B', candidate).decode().strip()
        if not re.fullmatch(r'RSI implementation attempt [0-9a-f]{32}', message):
            self.check(message)
        if git(repo, 'ls-tree', candidate, '--', '.github/workflows').strip():
            raise ValueError('Publication cannot trigger workflows from a candidate tree')
        meaningful = False
        code_extensions = {'.py', '.js', '.jsx', '.ts', '.tsx', '.mjs', '.cjs', '.go', '.rs', '.java', '.kt'}
        for status, name in zip(changes[:-1:2], changes[1:-1:2], strict=True):
            self.check(name)
            meaningful = meaningful or Path(name).suffix.lower() in code_extensions
            for revision in ((parent,) if status == 'D' else (candidate,)):
                mode = git(repo, '--literal-pathspecs', 'ls-tree', revision, '--', name).split(b' ', 1)[0]
                if mode not in (b'100644', b'100755'):
                    raise ValueError('Publication requires regular text files')
                self.check(git(repo, 'show', f'{revision}:{name}').decode())
        return meaningful


def _normalize(value: str) -> str:
    return ' '.join(re.findall(r"[\w'-]+", value.lower()))


def _without_model_completion_endpoints(value: str) -> str:
    return _MODEL_COMPLETION_ENDPOINT.sub('', value)


def _windows(words: list[str]):
    return (' '.join(words[i:i + 6]) for i in range(max(0, len(words) - 5)))


def verified_publications(campaign: Campaign, replay: dict, observatory: str) -> list[Publication]:
    """Publish verified retained implementation attempts, with evidence-bound result labels."""
    publications, _ = publication_reconciliation(campaign, replay, observatory)
    return publications


def publication_reconciliation(campaign: Campaign, replay: dict, observatory: str
                               ) -> tuple[list[Publication], list[dict[str, str]]]:
    """Return publishable attempts and a terminal status for every captured attempt."""
    if not re.fullmatch(r'https://rsi-observatory-production\.up\.railway\.app/rsi-observatory#[a-z0-9-]+',
                        observatory):
        raise ValueError('Supply an approved Observatory campaign link')
    attempt_jobs = campaign.attempt_jobs
    if not attempt_jobs:
        # Retain support for pre-attempt-aware legacy campaigns and their exact admission seal.
        if not campaign.admissions:
            return [], []
        snapshot = verify_snapshot(campaign.root, campaign.policy['fixed_snapshot'])
        cases = load_cases(campaign.root, snapshot)
        if not all(isinstance(case, FixedDevelopmentCase) for case in cases):
            raise ValueError('Publication requires an isolated fixed development roster')
        privacy = PublicationPrivacy(case for case in cases if isinstance(case, FixedDevelopmentCase))
        legacy_admissions = _verified_admissions(campaign, replay)
        _check_ancestry(campaign, legacy_admissions, privacy)
        return ([_publication(campaign, replay, round_id, entry, privacy, observatory)
                 for round_id, entry in sorted(legacy_admissions.items(), key=lambda item: item[1]['cycle'])
                 if entry['result'] or replay['status']['terminal']], [])
    try:
        snapshot = verify_snapshot(campaign.root, campaign.policy['fixed_snapshot'])
        cases = load_cases(campaign.root, snapshot)
        if not all(isinstance(case, FixedDevelopmentCase) for case in cases):
            raise ValueError('Publication requires an isolated fixed development roster')
        privacy = PublicationPrivacy(case for case in cases if isinstance(case, FixedDevelopmentCase))
    except (KeyError, ValueError, OSError) as error:
        return [], [{'attempt': job, 'status': 'quarantined',
                     'reason': f'Campaign privacy evidence could not be verified ({type(error).__name__}).'}
                    for job in attempt_jobs]
    terminal = bool(replay['status']['terminal'])
    rounds = _attempt_rounds(replay)
    verified: dict[str, dict] = {}
    statuses: list[dict[str, str]] = []
    for job in attempt_jobs:
        try:
            _, saved = _verify_attempt(campaign, replay, job, rounds)
            if saved is None:
                statuses.append({'attempt': job, 'status': 'skipped' if terminal else 'pending',
                                 'reason': 'No sealed candidate commit exists.'})
                continue
            if not privacy.commit(campaign.application, saved['lineage']['parent'],
                                  saved['implementation']['candidate']):
                statuses.append({'attempt': job, 'status': 'skipped',
                                 'reason': 'The sealed commit contains no application code or test changes.'})
                continue
            verified[job] = saved
        except subprocess.SubprocessError:
            statuses.append({'attempt': job, 'status': 'quarantined', 'reason': 'Sealed Git objects are unavailable.'})
        except (KeyError, ValueError) as error:
            statuses.append({'attempt': job, 'status': 'quarantined', 'reason': str(error)})
    publications, projected = _project_attempts(campaign, replay, verified, privacy, observatory)
    return publications, statuses + projected


def _project_attempts(campaign: Campaign, replay: dict, verified: dict[str, dict], privacy: PublicationPrivacy,
                      observatory: str) -> tuple[list[Publication], list[dict[str, str]]]:
    repo = campaign.application
    baseline = campaign.policy['baseline']
    if git(repo, 'rev-parse', f'{baseline}^{{tree}}').decode().strip() != campaign.policy['baseline_tree']:
        return [], [{'attempt': job, 'status': 'quarantined',
                     'reason': 'Publication starting tree differs from the owner seal.'} for job in verified]
    ancestry: dict[str, dict[str, str]] = {baseline: {}}
    publications = []
    statuses = []
    terminal = bool(replay['status']['terminal'])
    for job, entry in sorted(verified.items(), key=lambda item: (item[1]['cycle'], item[0])):
        parent, comparator = (entry['lineage'][key] for key in ('parent', 'comparator'))
        if parent not in ancestry or comparator not in ancestry:
            statuses.append({'attempt': job, 'status': 'quarantined',
                             'reason': 'Publication would expose unverified parent or comparator content.'})
            continue
        try:
            publication = _publication(campaign, replay, entry['plan']['round_id'], entry, privacy, observatory)
            required = ancestry[parent] | ancestry[comparator]
            ancestry[publication.candidate] = (required | {publication.candidate: publication.disclosure_digest}
                                               if publication.disclosure_digest else required)
            publication = replace(publication, ancestry_disclosures=tuple(sorted(required.items())))
            round_result = replay.get('rounds', {}).get(publication.round_id) or {}
            closed = round_result.get('hypothesis_disposition') == 'untested' and 'comparison' not in round_result
            if not terminal and not entry['result'] and not closed:
                status, reason = 'pending', 'Awaiting a canonical Evaluation or closure.'
            elif not git(repo, 'diff-tree', '--no-commit-id', '--name-only', '-r',
                         comparator, publication.candidate, '--').strip():
                status, reason = 'skipped', 'The candidate tree is identical to its comparator.'
            else:
                publications.append(publication)
                if publication.disclosure_digest or publication.ancestry_disclosures:
                    status, reason = 'quarantined', 'Exact owner disclosure approval is required.'
                else:
                    status, reason = 'publishable', 'Exact sealed candidate verified.'
        except subprocess.SubprocessError:
            status, reason = 'quarantined', 'Sealed Git objects are unavailable.'
        except (KeyError, ValueError) as error:
            status, reason = 'quarantined', str(error)
        statuses.append({'attempt': job, 'status': status, 'reason': reason})
    return publications, statuses


def _attempt_rounds(replay: dict) -> dict[str, tuple[int, dict]]:
    return {
        job_key(plan['round_id'], recovery=recovery): (cycle, plan)
        for cycle, selection in enumerate(replay['campaign']['selections'])
        if (plan := selection.get('plan'))
        for recovery in (False, True)
    }


def _verify_attempt(campaign: Campaign, replay: dict, job: str,
                    rounds: dict[str, tuple[int, dict]]) -> tuple[str, dict | None]:
    if job not in rounds:
        raise ValueError('Implementation attempt has no matching sealed research plan')
    cycle, plan = rounds[job]
    round_id = plan['round_id']
    if not _KEY.fullmatch(round_id):
        raise ValueError('Unexpected implementation round identity')
    recovery = job == job_key(round_id, recovery=True)
    directory = campaign.journal / 'rounds' / round_id
    plan_record = read_record(directory / 'plan.json')
    if plan_record['plan'] != plan:
        raise ValueError('Research plan differs from replay')
    result = replay.get('rsi_implementations', {}).get(job)
    if result is None or result['implementation'] is None:
        return round_id, None
    implementation = result['implementation']
    candidate = implementation.get('candidate')
    parent = implementation.get('parent')
    tree = implementation.get('tree')
    if not candidate:
        return round_id, None
    lineage = read_record(directory / 'lineage.json')
    if plan_record.get('lineage') != value_digest(lineage):
        raise ValueError('Research plan and candidate lineage seals differ')
    if (parent != lineage.get('parent') or not all(isinstance(value, str) and _SHA.fullmatch(value)
                                                    for value in (parent, candidate, tree,
                                                                  lineage.get('comparator', '')))):
        raise ValueError('Candidate or comparator differs from its sealed lineage')
    if (git(campaign.application, 'rev-parse', f'{candidate}^{{tree}}').decode().strip() != tree
            or git(campaign.application, 'rev-list', '--parents', '-n', '1', candidate).decode().split()
            != [candidate, parent]):
        raise ValueError('Candidate Git objects differ from the retained implementation seal')
    review_path = directory / ('recovery-review.json' if recovery else 'initial-review.json')
    evaluated = replay.get('rounds', {}).get(round_id) or {}
    exact_result: dict = {}
    if evaluated.get('candidate') == candidate and 'comparison' in evaluated:
        if evaluated.get('lineage') != lineage:
            raise ValueError('Paired result differs from the sealed candidate lineage')
        measurement_path = directory / 'campaign-measurement.json'
        if measurement_path.is_file() and read_record(measurement_path) != {
                'cycle': cycle, 'job': job, 'admission': implementation['commitment']}:
            raise ValueError('Paired result belongs to a different implementation attempt')
        exact_result = evaluated
    if 'measurement_classification' in exact_result:
        review = exact_result.get('fidelity_review')
    else:
        review = read_record(review_path) if review_path.is_file() else None
    tests = None
    if tests_digest := implementation.get('trusted_tests'):
        tests = read_record(campaign.journal / job / 'trusted-tests.json')
        if value_digest(tests) != tests_digest:
            raise ValueError('Trusted test evidence differs from the verified candidate seal')
    saved_admission = campaign.admissions.get(round_id)
    formal_admission = bool(saved_admission and saved_admission.get('job') == job and review
                            and review.get('verdict') == 'faithful'
                            and value_digest(review) == saved_admission.get('review')
                            and implementation.get('disposition') == 'passed'
                            and implementation.get('trusted_tests')
                            and implementation.get('commitment') == saved_admission.get('admission'))
    return round_id, {'plan': plan, 'review': review, 'implementation': implementation,
                      'lineage': lineage, 'result': exact_result, 'cycle': cycle,
                      'attempt_job': job, 'accounting': result, 'formal_admission': formal_admission,
                      'trusted_test_evidence': tests}


def _verified_admissions(campaign: Campaign, replay: dict) -> dict[str, dict]:
    selections = replay['campaign']['selections']
    verified = {}
    for round_id, saved in campaign.admissions.items():
        if not _KEY.fullmatch(round_id):
            raise ValueError('Invalid sealed round identifier')
        directory = campaign.journal / 'rounds' / round_id
        cycle = saved['cycle']
        plan = selections[cycle]['plan']
        recovery = saved['job'] == f'rsi-live-implementation-repair-{round_id}'
        review = read_record(directory / ('recovery-review.json' if recovery else 'initial-review.json'))
        implementation = replay['rsi_implementations'][saved['job']]['implementation']
        if (read_record(directory / 'campaign-admission.json') != saved
                or saved['job'] not in {f'rsi-live-implementation-{round_id}',
                                        f'rsi-live-implementation-repair-{round_id}'}
                or plan['round_id'] != round_id or read_record(directory / 'plan.json')['plan'] != plan
                or review['verdict'] != 'faithful' or value_digest(review) != saved['review']
                or implementation['disposition'] != 'passed' or not implementation['trusted_tests']
                or implementation['commitment'] != saved['admission']):
            raise ValueError('Publication requires the exact sealed and independently admitted implementation')
        lineage = read_record(directory / 'lineage.json')
        if (lineage['parent'] != implementation['parent']
                or not all(_SHA.fullmatch(value) for value in
                           (lineage['parent'], lineage['comparator'], implementation['candidate']))):
            raise ValueError('Publication lineage differs from admission')
        evaluated = replay['rounds'].get(round_id) or {}
        if 'comparison' in evaluated and (evaluated['candidate'] != implementation['candidate']
                                          or evaluated['lineage'] != lineage):
            raise ValueError('Paired result does not bind the publication lineage')
        verified[round_id] = {'plan': plan, 'review': review, 'implementation': implementation,
                              'lineage': lineage, 'result': evaluated, 'cycle': cycle}
    return verified


def _check_ancestry(campaign: Campaign, verified: dict[str, dict], privacy: PublicationPrivacy) -> None:
    baseline = campaign.policy['baseline']
    allowed = {baseline}
    repo = campaign.application
    if git(repo, 'rev-parse', f'{baseline}^{{tree}}').decode().strip() != campaign.policy['baseline_tree']:
        raise ValueError('Publication starting tree differs from the owner seal')
    for entry in sorted(verified.values(), key=lambda row: row['cycle']):
        implementation, lineage = entry['implementation'], entry['lineage']
        candidate = implementation['candidate']
        if lineage['parent'] not in allowed or lineage['comparator'] not in allowed:
            raise ValueError('Publication would expose unadmitted ancestry')
        if git(repo, 'rev-parse', f'{candidate}^{{tree}}').decode().strip() != implementation['tree']:
            raise ValueError('Publication candidate tree differs from the admission seal')
        privacy.commit(repo, lineage['parent'], candidate)
        allowed.add(candidate)


def _publication(campaign: Campaign, replay: dict, round_id: str, entry: dict, privacy: PublicationPrivacy,
                 observatory: str) -> Publication:
    base = f'rsi/{campaign.digest}/compare-{entry["lineage"]["comparator"]}'
    attempt_id = entry.get('attempt_job', '')
    identity_source = [campaign.digest, round_id, attempt_id] if attempt_id else [campaign.digest, round_id]
    identity = value_digest(identity_source)[:24]
    head = f'rsi/{campaign.digest}/round-{identity}'
    marker = f'<!-- pcg-rsi:{campaign.digest}:{identity} -->'
    title = f'RSI research · Round {entry["cycle"] + 1}'
    if attempt_id:
        title += ' · correction' if attempt_id == job_key(round_id, recovery=True) else ' · initial attempt'
    scientific_commitment = _commitment_text(campaign, entry, privacy)
    candidate = entry['implementation']['candidate']
    # Only protected evidence exposure requires exact approval after a clean disclosure scan.
    disclosure = (value_digest([candidate, scientific_commitment])
                  if _used_private_observations(campaign, replay, entry['cycle']) else None)
    export = entry | {'include_assessment_prose': disclosure is None}
    assessment = _attempt_assessment(export, privacy) if attempt_id else (
        '## Attempt assessment\n\nSealed regression and acceptance checks passed. '
        'Independent fidelity review: **faithful**.')
    commitment = '\n\n'.join((scientific_commitment, assessment))
    outcome = (_attempt_outcome_text(campaign, replay, export, privacy) if attempt_id
               else _outcome_text(campaign, replay, round_id, export, privacy))
    body = '\n\n'.join((marker, commitment, outcome,
                        f'[Observatory campaign replay]({observatory})')) + '\n'
    return Publication(campaign.repository, campaign.application, campaign.policy['baseline'], head, base,
                       candidate, entry['lineage']['comparator'], title, body, marker, round_id, disclosure,
                       entry['lineage']['parent'], attempt_id)


def with_recovered_measurements(records: list[Publication], campaign: Campaign, recovery: dict) -> list[Publication]:
    """Append verified aggregate results using exact historical attempt identities."""
    if recovery['source_grant'] != campaign.digest or recovery['snapshot'] != campaign.policy['fixed_snapshot']:
        raise ValueError('Recovered measurements belong to a different campaign or roster')
    recovered = {entry['job']: entry for entry in recovery['measurements']}
    if len(recovered) != len(recovery['measurements']) or not recovered.keys() <= set(campaign.attempt_jobs):
        raise ValueError('Recovered measurements contain an unknown or duplicate attempt identity')
    return [_with_recovered_measurement(record, recovered[record.attempt_id])
            if record.attempt_id in recovered else record for record in records]


def _with_recovered_measurement(record: Publication, recovered: dict) -> Publication:
    if (recovered['candidate'], recovered['parent'], recovered['comparator'], recovered['round']) != (
            record.candidate, record.parent, record.comparator, record.round_id):
        raise ValueError('Recovered measurement differs from the exact published lineage')
    classification = {
        'faithful_development_test': 'Faithful development test',
        'exploratory': 'Exploratory measurement',
        'incomplete': 'Incomplete measurement',
    }[recovered['measurement_classification']]
    review = recovered['fidelity_review']
    fidelity = {'faithful': 'Faithful', 'unfaithful': 'Unfaithful', 'uncertain': 'Uncertain'}[
        review['verdict']] if review is not None else 'Unavailable'
    disposition = {
        'supported': 'Supported', 'refuted': 'Refuted', 'inconclusive': 'Inconclusive',
        'exploratory': 'Exploratory', 'untested': 'Untested',
    }[recovered['recovered_hypothesis_disposition']]
    text = ['## Separate retained measurement', '',
            f'**{classification}.** Performance-blind fidelity review: **{fidelity}**. '
            f'Recovered hypothesis disposition: **{disposition}**. The original campaign disposition remains '
            '**Untested**. This recovery carries no promotion authority.', '',
            '| Metric | Sealed comparator | Retained implementation | Delta |',
            '| --- | ---: | ---: | ---: |']
    comparison = recovered['comparison']
    for metric in _METRICS:
        left, right = (comparison[arm].get(metric) for arm in ('left', 'right'))
        delta = comparison['deltas'].get(metric)
        delta_text = f'{delta:+.6f}' if delta is not None else 'Withheld'
        text.append(f'| {metric} | {_metric(left)} | {_metric(right)} | {delta_text} |')
    return replace(record, body=f'{record.body}\n' + '\n'.join(text) + '\n')


def _attempt_assessment(entry: dict, privacy: PublicationPrivacy) -> str:
    implementation = entry['implementation']
    review = entry.get('review')
    include_prose = entry.get('include_assessment_prose', True)
    if review:
        review_text = f'Independent fidelity review: **{privacy.text(review["verdict"])}**.'
        if include_prose and review.get('rationale'):
            review_text += ' ' + privacy.optional_text(review['rationale'])
        if include_prose and review.get('discrepancies'):
            review_text += ' Review observations: ' + privacy.optional_text('; '.join(review['discrepancies']))
    elif entry.get('result', {}).get('measurement_classification') == 'awaiting_fidelity_review':
        review_text = 'Independent fidelity review: **pending**.'
    else:
        review_text = 'Independent fidelity review: unavailable for this attempt.'
    if entry.get('formal_admission'):
        review_text += ' The sealed admission record verifies.'
    accounting = entry.get('accounting') or {}
    disposition = privacy.text(str(implementation.get('disposition', 'unavailable')))
    development_disposition = implementation.get('development_disposition')
    development = (f' Development outcome: **{privacy.text(str(development_disposition))}**.'
                   if development_disposition is not None else '')
    reasons = [value for value in (implementation.get('blocker'), implementation.get('context_feedback'))
               if isinstance(value, str) and value.strip()]
    reason = ''
    if include_prose and reasons:
        reason = ' Recorded implementation finding: ' + privacy.optional_text('; '.join(reasons))
    tests = entry.get('trusted_test_evidence')
    test_outcomes = 'Trusted regression and acceptance outcomes were unavailable for this attempt.'
    if tests:
        regression = tests['application']
        scenarios = tests['acceptance'].get('scenarios', {})
        passed = regression.get('passed_tests')
        application = (f'{passed} application tests passed with exit status {regression["exit_code"]}.'
                       if type(passed) is int else 'Trusted application regression was unavailable.')
        acceptance_outcome = (f'{sum(scenarios.values())} of {len(scenarios)} protected acceptance checks passed.'
                              if scenarios else 'Protected acceptance results were unavailable.')
        test_outcomes = f'{application} {acceptance_outcome}'
    spent = accounting.get('settled_usd')
    return (f'## Attempt assessment\n\nImplementation disposition: **{disposition}**.{development}{reason}\n\n'
            f'{review_text}\n\n{test_outcomes}\n\nResearch expenditure, coding settlement: {_usd(spent)}.')


def _attempt_outcome_text(campaign: Campaign, replay: dict, entry: dict,
                          privacy: PublicationPrivacy) -> str:
    result = entry['result']
    if result:
        text = _outcome_text(campaign, replay, entry['plan']['round_id'], entry, privacy)
        classification = result.get('measurement_classification')
        label = _MEASUREMENT_LABELS.get(classification, 'Measured candidate')
        if _promoted(replay, entry['plan']['round_id'], entry['implementation']['candidate']):
            label += ' · Promoted architecture'
        return f'## Exact attempt measurement\n\n**{label}.**\n\n{text}'
    rejected = (entry.get('review') or {}).get('verdict') in ('unfaithful', 'uncertain')
    label = 'Rejected implementation. ' if rejected or entry['implementation'].get('disposition') != 'passed' else ''
    return (f'## Evaluation and disposition\n\n**{label}Untested attempt.** '
            'No paired comparison is bound to this exact candidate.')


def _used_private_observations(campaign: Campaign, replay: dict, cycle: int) -> bool:
    if campaign.policy['live']['campaign'].get('continuation'):
        return True
    for index, selection in enumerate(replay['campaign']['selections'][:cycle + 1]):
        for turn in range(selection['turns']):
            path = research_turn_path(campaign.journal, index, turn) / 'outcome.json'
            row = read_record(path)
            if (row.get('status') == 'accepted'
                    and row.get('tool') in ('read_team_evidence', 'clarify_team_evidence')
                    and _uses_case_evidence(row['result'])):
                return True
    return False


def _uses_case_evidence(result: dict) -> bool:
    invalid = 'Retained research evidence read has an invalid shape.'
    if not isinstance(result, dict):
        raise ValueError(invalid)
    if 'observations' in result:
        observations = result['observations']
        if set(result) != {'observations'} or not isinstance(observations, list) or not observations:
            raise ValueError(invalid)
    else:
        observations = [result]
    if any(not isinstance(item, dict) or not isinstance(item.get('evidence'), str) or not item['evidence']
           for item in observations):
        raise ValueError(invalid)
    return any(_case_evidence_read(item) for item in observations)


def _case_evidence_read(result: dict) -> bool:
    handle = result['evidence']
    if result.get('document'):
        return False
    if handle.startswith('case-') or _CASE_REFERENCE.search(handle):
        return True
    # Round and comparison reads may include per-Case rows under an aggregate handle.
    # The native reader can return a truncated string representation of structured data.
    observation = result.get('observation')
    return (handle == 'comparison' or handle.startswith('round-')) and bool(_CASE_ROWS.search(str(observation)))


def _commitment_text(campaign: Campaign, entry: dict, privacy: PublicationPrivacy) -> str:
    plan, lineage, implementation = entry['plan'], entry['lineage'], entry['implementation']
    hypothesis, treatment = plan['hypothesis'], plan['intervention']
    acceptance = '\n'.join(f'- {privacy.text(term)}' for term in treatment['acceptance'])
    hypothesis_text = _hypothesis_text(hypothesis, privacy)
    uncertainty = privacy.text(treatment['uncertainty']) if treatment.get('uncertainty') else ''
    attempt = entry.get('attempt_job')
    attempt_line = f'Attempt `{privacy.text(attempt)}`\n\n' if attempt else ''
    architecture = campaign.policy.get('starting_architecture')
    architecture_label = f'{privacy.text(architecture)} ' if architecture else ''
    return (f'## Scientific commitment\n\nCampaign `{campaign.digest}` · Round {entry["cycle"] + 1} '
            f'(`{privacy.text(plan["round_id"])}`)\n\n{attempt_line}'
            f'Starting architecture {architecture_label}`{campaign.policy["baseline"]}` · Parent `{lineage["parent"]}`\n\n'
            f'Comparator `{lineage["comparator"]}` · Candidate `{implementation["candidate"]}`\n\n'
            f'Harness: {privacy.text(campaign.policy.get("coding_harness", "opencode"))} '
            f'{privacy.text(campaign.policy.get("coding_profile", "legacy"))} · '
            f'Coding model: {privacy.text(campaign.policy.get("coding_model", "deepseek-v4-pro"))}\n\n'
            f'{hypothesis_text}\n\n'
            f'## Implementation specification\n\n{privacy.text(treatment["specification"])}\n\n'
            f'{privacy.text(treatment["parent_rationale"])}\n\n{uncertainty}\n\n{acceptance}').rstrip()


def _hypothesis_text(hypothesis: dict, privacy: PublicationPrivacy) -> str:
    statements = [f'**{label}**  \n{privacy.text(hypothesis[key])}' for key, label in (
        ('mechanism', 'Hypothesis'), ('prediction', 'Prediction'), ('contrast', 'Contrast'),
        ('disconfirmation', 'Disconfirmation')) if hypothesis.get(key)]
    for key, heading in (('observations', 'Motivating observations'), ('rivals', 'Rival explanations')):
        if values := hypothesis.get(key):
            items = '\n'.join(f'- {privacy.optional_text(value)}' for value in values)
            statements.append(f'**{heading}**\n\n{items}')
    return '\n\n'.join(statements)


def _outcome_text(campaign: Campaign, replay: dict, round_id: str, entry: dict,
                  privacy: PublicationPrivacy) -> str:
    comparison = entry['result'].get('comparison')
    cycles = replay['campaign']['cycles']
    cycle: dict = next((item for item in cycles if item.get('round') == round_id), {})
    if comparison:
        metrics = ['| Metric | Comparator | Treatment | Delta |', '| --- | ---: | ---: | ---: |']
        for name in _METRICS:
            left, right = (comparison[arm].get(name) for arm in ('left', 'right'))
            delta = comparison['deltas'].get(name)
            delta_text = f'{delta:+.6f}' if delta is not None else 'Withheld'
            metrics.append(f'| {name} | {_metric(left)} | {_metric(right)} | {delta_text} |')
        detail = '\n'.join(metrics)
        outcome = privacy.text(entry['result']['hypothesis_disposition'])
    else:
        closed = cycle or replay['status'].get('terminal')
        outcome = 'untested' if closed else 'awaiting paired Evaluation'
        detail = 'No verified paired result is recorded.'
    interpretation = cycle.get('interpretation') or {}
    if _promoted(replay, round_id, entry['implementation']['candidate']):
        decision = 'promote'
    else:
        default = 'none' if cycle or replay['status'].get('terminal') else 'pending'
        decision = interpretation.get('decision', default)
    incumbent = cycle.get('incumbent') or replay['campaign']['incumbent']
    costs = _evaluation_costs(campaign, entry['lineage']['comparator'], entry['implementation']['candidate'], comparison)
    if not entry.get('attempt_job'):
        status = next(value for value in replay['rsi_implementations'].values()
                      if value['implementation'] == entry['implementation'])
        costs += f'\n\nVerified coding settlement: {_usd(status.get("settled_usd"))}.'
    if replay['status'].get('terminal') and campaign.wallet:
        funding = funding_status(campaign.wallet, campaign.root)
        costs += '\n\nCampaign wallet totals (including application inference): ' + ', '.join(
            f'{provider} {_usd(terms["verified_usd"])} settled, {_usd(terms["outstanding_usd"])} outstanding'
            for provider, terms in funding.items()) + '.'
    interpretation_text = '\n\n'.join(privacy.optional_text(interpretation[name]) for name in
        ('interpretation', 'rationale', 'remaining_uncertainty', 'reason') if interpretation.get(name))
    if interpretation and not entry.get('include_assessment_prose', True):
        interpretation_text = 'The verified Coordinator interpretation is recorded in the campaign.'
    if interpretation_text:
        interpretation_text = f'\n\n## Scientific interpretation\n\n{interpretation_text}'
    if entry['lineage']['comparator'] != entry['lineage']['parent']:
        detail += ('\n\nGitHub displays a merge-base diff for diverged branches. For the exact scientific '
                   f'contrast run `git diff {entry["lineage"]["comparator"]} {entry["implementation"]["candidate"]}`.')
    return (f'## Evaluation and disposition\n\nHypothesis disposition: **{outcome}**. Incumbent decision: '
            f'{privacy.text(decision)}. Incumbent: `{incumbent}`.\n\n{detail}\n\n'
            f'{costs}{interpretation_text}\n\n'
            'Scientific promotion is recorded in RSI independently of GitHub.')


def _promoted(replay: dict, round_id: str, candidate: str) -> bool:
    return any(event['round_id'] == round_id and event['to'] == candidate
               for event in replay.get('promotions', ()))


def _metric(value: float | None) -> str:
    return f'{value:.6f}' if value is not None else 'Unavailable'


def _evaluation_costs(campaign: Campaign, comparator: str, candidate: str, comparison: dict | None) -> str:
    if not comparison:
        return 'Application inference cost and Evaluation expenditure are unavailable.'
    left, right = (comparison[arm].get('operations', {}) for arm in ('left', 'right'))
    application = (_inference_cost(campaign, comparator, left), _inference_cost(campaign, candidate, right))
    judging = tuple(operation.get('incremental_evaluation_usd') if operation.get('protected_rsi_graph')
                    or not operation.get('architecture_graph_attempts') else None for operation in (left, right))
    return ('## Expenditure\n\n'
            '| Recorded cost | Comparator | Candidate |\n| --- | ---: | ---: |\n'
            f'| Application inference (usage at committed tariff) | {_usd(application[0])} | {_usd(application[1])} |\n'
            f'| Evaluation (research evidence judging) | {_usd(judging[0])} | {_usd(judging[1])} |')


def _inference_cost(campaign: Campaign, commit: str, operations: dict) -> Decimal | float | None:
    digest = operations.get('protected_rsi_graph')
    if not digest:
        return operations.get('architecture_usd')
    # The native Evaluation replay already checked graph custody and provider receipts.
    publication = read_rsi_publication(campaign.root, digest)
    if publication.live is None or publication.live.runtime.candidate != commit or publication.retained_baseline:
        return None
    limits = allowance('parent' if publication.live.runtime.parent is None else 'candidate')
    total = Decimal(0)
    for observation in publication.observations.values():
        responses = [exchange.response for exchange in observation.exchanges
                     if exchange.disposition == 'substituted' and exchange.response is not None]
        if len(responses) != observation.paid_calls:
            return None
        for response in responses:
            usage = response_usage(json.dumps(response).encode(), stream=False, model=limits.model)
            inputs, outputs, cached = usage.input_tokens, usage.output_tokens, usage.cached_tokens or 0
            if (inputs is None or outputs is None or not 0 <= cached <= inputs <= limits.input_limit
                    or not 0 <= outputs <= limits.output_limit):
                return None
            total += limits.usd(usage)
    return total


def _usd(value: Decimal | float | str | None) -> str:
    return 'Unavailable' if value is None else f'US${Decimal(str(value)):.6f}'
