"""Project verified RSI records into private application-repository publications."""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from html import escape
from pathlib import Path
import re
import subprocess

from private_client_graph.research.benchmark_v5.fixed_development import FixedDevelopmentCase
from private_client_graph.research.benchmark_v5.snapshot import load_cases, verify_snapshot
from private_client_graph.research.benchmark_v5.storage import read_record
from private_client_graph.research.live_accounting import read_task
from private_client_graph.research.provider_funding import WalletPolicy, funding_status
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.rsi.git_store import git

from .rsi_campaign_turn import research_turn_path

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
_SENSITIVE = re.compile(
    r'(?i)(?:https?://|/Users/|/home/|https?%3a|AKIA[A-Z0-9]{16}|github_pat_|gh[pousr]_|'
    r'-----BEGIN [A-Z ]*PRIVATE KEY-----|\bsk-[a-z0-9_-]{12,}|\bBearer\s+[a-z0-9_.-]{12,})')
_HOST_INTERCEPTED_ENDPOINT = 'https://model.invalid/chat/completions'
_METRICS = ('graph_f1', 'evidence_adjusted_f1', 'proof_completion')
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
        if len(value) > 24_000 or _SENSITIVE.search(_without_host_intercepted_endpoint(value)):
            raise ValueError('Publication text requires private owner review')
        value = _PROTECTED_ID.sub('[sealed reference]', _CASE_REFERENCE.sub('[development Case]', value))
        if self._endpoints:
            value = self._endpoints.sub('[benchmark entity]', value)
        self.check(value, code=False)
        # Render model-authored text as inert Markdown prose. Suppress GitHub mentions.
        return escape(value).replace('@', '&#64;').replace('![', '&#33;[')

    def check(self, value: str, *, code: bool = True) -> None:
        if ((code and (_CASE_REFERENCE.search(value) or _PROTECTED_ID.search(value) or
                       self._endpoints and self._endpoints.search(value))) or _SENSITIVE.search(
                           _without_host_intercepted_endpoint(value))):
            raise ValueError('Publication content requires private owner review')
        normalized = _normalize(value)
        if self.passages.intersection(_windows(normalized.split())) or any(
                f' {passage} ' in f' {normalized} ' for passage in self.exact):
            raise ValueError('Publication content overlaps private Source material')

    def commit(self, repo: Path, parent: str, candidate: str) -> bool:
        if git(repo, 'rev-list', '--parents', '-n', '1', candidate).decode().split() != [candidate, parent]:
            raise ValueError('Publication candidate has a different sealed parent')
        changes = git(repo, 'diff-tree', '--no-commit-id', '--no-renames', '--name-status', '-r',
                       parent, candidate, '--').decode().splitlines()
        message = git(repo, 'show', '-s', '--format=%B', candidate).decode().strip()
        if not re.fullmatch(r'RSI implementation attempt [0-9a-f]{32}', message):
            self.check(message)
        if git(repo, 'ls-tree', candidate, '--', '.github/workflows').strip():
            raise ValueError('Publication cannot trigger workflows from a candidate tree')
        meaningful = False
        code_extensions = {'.py', '.js', '.jsx', '.ts', '.tsx', '.mjs', '.cjs', '.go', '.rs', '.java', '.kt'}
        for change in changes:
            status, name = change.split('\t', 1)
            self.check(name)
            meaningful = meaningful or Path(name).suffix.lower() in code_extensions
            for revision in ((parent,) if status == 'D' else (candidate,)):
                mode = git(repo, 'ls-tree', revision, '--', name).split(b' ', 1)[0]
                if mode not in (b'100644', b'100755'):
                    raise ValueError('Publication requires regular text files')
                self.check(git(repo, 'show', f'{revision}:{name}').decode())
        return meaningful


def _normalize(value: str) -> str:
    return ' '.join(re.findall(r"[\w'-]+", value.lower()))


def _without_host_intercepted_endpoint(value: str) -> str:
    return value.replace(_HOST_INTERCEPTED_ENDPOINT, '')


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
                 for round_id, entry in sorted(legacy_admissions.items(), key=lambda item: item[1]['cycle'])], [])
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
    selections = replay['campaign']['selections']
    rounds = {selection['plan']['round_id']: (cycle, selection['plan'])
              for cycle, selection in enumerate(selections) if 'plan' in selection}
    verified: dict[str, dict] = {}
    statuses: list[dict[str, str]] = []
    for job in attempt_jobs:
        try:
            round_id, saved = _verify_attempt(campaign, replay, job, rounds)
            if saved is None:
                statuses.append({'attempt': job, 'status': 'skipped', 'reason': 'No sealed candidate commit exists.'})
                continue
            if not privacy.commit(campaign.application, saved['lineage']['parent'],
                                  saved['implementation']['candidate']):
                statuses.append({'attempt': job, 'status': 'skipped',
                                 'reason': 'The sealed commit contains no application code or test changes.'})
                continue
            verified[job] = saved
        except (KeyError, ValueError, UnicodeDecodeError, subprocess.SubprocessError) as error:
            statuses.append({'attempt': job, 'status': 'quarantined', 'reason': str(error)})
    ancestry_failures = _attempt_ancestry_failures(campaign, verified)
    for job, reason in ancestry_failures.items():
        statuses.append({'attempt': job, 'status': 'quarantined', 'reason': reason})
        verified.pop(job)
    publications = []
    for job, entry in sorted(verified.items(), key=lambda item: (item[1]['cycle'], item[0])):
        try:
            publication = _attempt_publication(campaign, replay, job, entry, privacy, observatory)
            publications.append(publication)
            if publication.disclosure_digest is not None:
                statuses.append({'attempt': job, 'status': 'quarantined',
                                 'reason': 'Exact owner disclosure approval is required.'})
            else:
                statuses.append({'attempt': job, 'status': 'publishable',
                                 'reason': 'Exact sealed candidate verified.'})
        except (KeyError, ValueError, UnicodeDecodeError) as error:
            statuses.append({'attempt': job, 'status': 'quarantined', 'reason': str(error)})
    return publications, statuses


def _verify_attempt(campaign: Campaign, replay: dict, job: str,
                    rounds: dict[str, tuple[int, dict]]) -> tuple[str, dict | None]:
    match = re.fullmatch(r'rsi-live-implementation(?:-repair)?-([a-z0-9][a-z0-9_-]{0,63})', job)
    if not match:
        raise ValueError('Unexpected implementation job identity')
    round_id = match.group(1)
    if round_id not in rounds:
        raise ValueError('Implementation attempt has no matching sealed research plan')
    cycle, plan = rounds[round_id]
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
    review_path = directory / ('recovery-review.json' if '-repair-' in job else 'initial-review.json')
    review = read_record(review_path) if review_path.is_file() else None
    evaluated = replay.get('rounds', {}).get(round_id) or {}
    exact_result = (evaluated if evaluated.get('candidate') == candidate
                    and 'comparison' in evaluated else {})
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


def _attempt_ancestry_failures(campaign: Campaign, attempts: dict[str, dict]) -> dict[str, str]:
    baseline = campaign.policy['baseline']
    repo = campaign.application
    if git(repo, 'rev-parse', f'{baseline}^{{tree}}').decode().strip() != campaign.policy['baseline_tree']:
        return dict.fromkeys(attempts, 'Publication starting tree differs from the owner seal')
    safe = {baseline}
    denied = {}
    for job, entry in sorted(attempts.items(), key=lambda item: (item[1]['cycle'], item[0])):
        lineage = entry['lineage']
        if lineage['parent'] not in safe or lineage['comparator'] not in safe:
            denied[job] = 'Publication would expose unverified parent or comparator content.'
        else:
            safe.add(entry['implementation']['candidate'])
    return denied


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
    title = (f'RSI experiment · Round {entry["cycle"] + 1}' +
             (f' · {"correction" if "-repair-" in attempt_id else "initial attempt"}' if attempt_id else ''))
    commitment = (_attempt_commitment_text(campaign, entry, privacy) if attempt_id
                  else _commitment_text(campaign, entry, privacy))
    treatment = entry['plan']['intervention']
    original = '\n'.join((treatment['specification'], *treatment['acceptance']))
    candidate = entry['implementation']['candidate']
    try:
        privacy.check(original)
        disclosure = (value_digest([candidate, commitment])
                      if _used_private_observations(campaign, replay, entry['cycle']) else None)
    except ValueError:
        # Protected inputs were in the causal path to the patch. Require exact
        # owner review of the sealed code and the redacted commitment together.
        disclosure = value_digest([candidate, commitment])
    outcome = (_attempt_outcome_text(campaign, replay, entry, privacy) if attempt_id
               else _outcome_text(campaign, replay, round_id, entry, privacy))
    body = '\n\n'.join((marker, commitment, outcome,
                        f'[Observatory campaign replay]({observatory})')) + '\n'
    return Publication(campaign.repository, campaign.application, campaign.policy['baseline'], head, base,
                       candidate, entry['lineage']['comparator'], title, body, marker, round_id, disclosure,
                       entry['lineage']['parent'], attempt_id)


def _attempt_publication(campaign: Campaign, replay: dict, job: str, entry: dict,
                         privacy: PublicationPrivacy, observatory: str) -> Publication:
    entry['attempt_job'] = job
    return _publication(campaign, replay, entry['plan']['round_id'], entry, privacy, observatory)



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


def _attempt_commitment_text(campaign: Campaign, entry: dict, privacy: PublicationPrivacy) -> str:
    plan, lineage, implementation = entry['plan'], entry['lineage'], entry['implementation']
    hypothesis, treatment = plan['hypothesis'], plan['intervention']
    acceptance = '\n'.join(f'- {privacy.text(term)}' for term in treatment['acceptance'])
    review = entry.get('review')
    review_text = (f'Independent fidelity review: **{privacy.text(review["verdict"])}**. '
                   f'{privacy.text(review.get("rationale", ""))}' +
                   (' Review observations: ' + privacy.text('; '.join(review['discrepancies']))
                    if review.get('discrepancies') else '') if review else
                   'Independent fidelity review: unavailable for this attempt.')
    if entry.get('formal_admission'):
        review_text += ' The legacy sealed admission record also verifies; trusted checks passed.'
    accounting = entry.get('accounting') or {}
    disposition = privacy.text(str(implementation.get('disposition', 'unavailable')))
    development_disposition = implementation.get('development_disposition')
    development = (f' Development outcome: **{privacy.text(str(development_disposition))}**.'
                   if development_disposition is not None else '')
    reasons = [value for value in (implementation.get('blocker'), implementation.get('context_feedback'))
               if isinstance(value, str) and value.strip()]
    reason = (' Recorded implementation finding: ' + privacy.text('; '.join(reasons))
              if reasons else ' Implementation termination reason: not recorded.')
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
    settlement = (f' Verified coding settlement: US${privacy.text(str(spent))}.' if spent is not None else '')
    return (f'## Scientific commitment\n\nCampaign `{campaign.digest}` · Round {entry["cycle"] + 1}\n\n'
            f'Attempt: `{privacy.text(entry["attempt_job"])}` · Implementation disposition: **{disposition}**.'
            f'{development}{reason}\n\n'
            f'Starting architecture `{campaign.policy["baseline"]}` · Parent `{lineage["parent"]}`\n\n'
            f'Comparator `{lineage["comparator"]}` · Candidate `{implementation["candidate"]}`\n\n'
            f'Harness: {privacy.text(campaign.policy.get("coding_harness", "opencode"))} '
            f'{privacy.text(campaign.policy.get("coding_profile", "legacy"))} · '
            f'Coding model: {privacy.text(campaign.policy.get("coding_model", "deepseek-v4-pro"))}\n\n'
            f'{privacy.text(hypothesis["mechanism"])}\n\n{privacy.text(hypothesis["prediction"])}\n\n'
            f'## Implementation specification\n\n{privacy.text(treatment["specification"])}\n\n'
            f'{privacy.text(treatment["parent_rationale"])}\n\n{acceptance}\n\n'
            f'## Attempt assessment\n\n{review_text} {test_outcomes}{settlement}')


def _attempt_outcome_text(campaign: Campaign, replay: dict, entry: dict,
                          privacy: PublicationPrivacy) -> str:
    result = entry['result']
    if result:
        text = _outcome_text(campaign, replay, entry['plan']['round_id'], entry, privacy)
        classification = result.get('measurement_classification')
        if classification:
            return (f'## Exact attempt measurement\n\n**{privacy.text(classification.replace("_", " "))}**. '
                    'The paired comparison matches this exact candidate.\n\n' + text)
        return '## Exact attempt measurement\n\nThe paired comparison matches this exact candidate.\n\n' + text
    return ('## Evaluation and disposition\n\n**Untested attempt.** No paired comparison is bound to this exact candidate. '
            'The round may contain a different candidate or a terminal outcome; those results are not attributed here.')


def _used_private_observations(campaign: Campaign, replay: dict, cycle: int) -> bool:
    if campaign.policy['live']['campaign'].get('continuation'):
        return True
    for index, selection in enumerate(replay['campaign']['selections'][:cycle + 1]):
        for turn in range(selection['turns']):
            path = research_turn_path(campaign.journal, index, turn) / 'outcome.json'
            row = read_record(path)
            if (row.get('status') == 'accepted'
                    and row.get('tool') in ('read_team_evidence', 'clarify_team_evidence')
                    and _CASE_REFERENCE.search(row['result']['evidence'])):
                return True
    return False


def _commitment_text(campaign: Campaign, entry: dict, privacy: PublicationPrivacy) -> str:
    plan, lineage, implementation = entry['plan'], entry['lineage'], entry['implementation']
    hypothesis, treatment = plan['hypothesis'], plan['intervention']
    acceptance = '\n'.join(f'- {privacy.text(term)}' for term in treatment['acceptance'])
    return (f'## Scientific commitment\n\nCampaign `{campaign.digest}` · Round {entry["cycle"] + 1}\n\n'
            f'Starting architecture `{campaign.policy["baseline"]}` · Parent `{lineage["parent"]}`\n\n'
            f'Comparator `{lineage["comparator"]}` · Candidate `{implementation["candidate"]}`\n\n'
            f'Harness: {privacy.text(campaign.policy.get("coding_harness", "opencode"))} '
            f'{privacy.text(campaign.policy.get("coding_profile", "legacy"))} · '
            f'Coding model: {privacy.text(campaign.policy.get("coding_model", "deepseek-v4-pro"))}\n\n'
            f'{privacy.text(hypothesis["mechanism"])}\n\n{privacy.text(hypothesis["prediction"])}\n\n'
            f'## Implementation specification\n\n{privacy.text(treatment["specification"])}\n\n'
            f'{privacy.text(treatment["parent_rationale"])}\n\n{acceptance}\n\n'
            f'## Independent admission\n\nSealed regression and acceptance checks passed. '
            f'Independent fidelity review: **faithful**. {privacy.text(entry["review"]["rationale"])}')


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
    decision = (cycle.get('interpretation') or {}).get('decision', 'pending' if not cycle else 'none')
    incumbent = cycle.get('incumbent') or replay['campaign']['incumbent']
    start = datetime.fromisoformat(read_record(campaign.journal / 'grant.json')['authorized_at'])
    terminal = replay['status'].get('terminal')
    marker = campaign.journal / ('terminal.json' if terminal else f'rounds/{round_id}/' +
                                 ('result.json' if comparison else 'campaign-admission.json'))
    elapsed = max(0, int(marker.stat().st_mtime - start.timestamp()))
    status = next(value for value in replay['rsi_implementations'].values()
                  if value['implementation'] == entry['implementation'])
    charge = status.get('settled_usd')
    costs = (f'Coding settlement recorded US${charge} in the native ledger.' if charge is not None
             else 'A separate verified coding settlement is unavailable.')
    if terminal and campaign.wallet:
        funding = funding_status(campaign.wallet, campaign.root)
        costs += ' ' + ' '.join(f'{provider} verified settlement US${terms["verified_usd"]}, '
                              f'outstanding US${terms["outstanding_usd"]}.'
                              for provider, terms in funding.items())
    if entry['lineage']['comparator'] != entry['lineage']['parent']:
        detail += ('\n\nGitHub displays a merge-base diff for diverged branches. For the exact scientific '
                   f'contrast run `git diff {entry["lineage"]["comparator"]} {entry["implementation"]["candidate"]}`.')
    return (f'## Evaluation and disposition\n\nStatus: **{outcome}**. Incumbent decision: '
            f'{privacy.text(decision)}. Incumbent: `{incumbent}`.\n\n{detail}\n\n'
            f'{costs} '
            f'Elapsed campaign time at the recorded cutoff: {elapsed} seconds. '
            'Scientific promotion is recorded in RSI independently of GitHub.')


def _metric(value: float | None) -> str:
    return f'{value:.6f}' if value is not None else 'Unavailable'
