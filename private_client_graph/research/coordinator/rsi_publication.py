"""Project verified RSI records into private application-repository publications."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from html import escape
from pathlib import Path
import re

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
_HACKATHON = '718b66243a584b9af931bc4846e289cab2a708ae'
_DESTINATIONS = {
    _STARTER: 'alistairkung/private-client-graph-starter',
    _ENRICHED_STARTER: 'alistairkung/private-client-graph-starter',
    _AGENTIC_STARTER: 'alistairkung/private-client-graph-starter',
    _HACKATHON: 'alistairkung/private-client-graph-rsi',
}
_PROTECTED_ID = re.compile(r'(?<![0-9a-f])[0-9a-f]{32,64}(?![0-9a-f])', re.IGNORECASE)
_CASE_REFERENCE = re.compile(r'\b(?:case-)?v4_[a-z0-9_]+\b', re.IGNORECASE)
_SENSITIVE = re.compile(
    r'(?i)(?:https?://|/Users/|/home/|https?%3a|AKIA[A-Z0-9]{16}|github_pat_|gh[pousr]_|'
    r'-----BEGIN [A-Z ]*PRIVATE KEY-----|\bsk-[a-z0-9_-]{12,}|\bBearer\s+[a-z0-9_.-]{12,})')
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

    @classmethod
    def capture(cls, root: Path) -> 'Campaign':
        """Capture admissions before replay so a newly written record waits for the next pass."""
        journal = Path(read_task(root)['ledger']) / 'coordinator'
        grant = read_record(journal / 'grant.json')
        if value_digest(grant['plan']) != grant['digest']:
            raise ValueError('The retained campaign grant does not match its seal')
        policy = grant['plan']['spec']['rsi_study']
        if Path(policy['live']['campaign']['root']) != root or policy.get('fixture'):
            raise ValueError('Publish only an owner-authorized, real RSI campaign root')
        destination = _DESTINATIONS.get(policy['baseline'])
        if destination is None or (policy['baseline'] in (_STARTER, _ENRICHED_STARTER, _AGENTIC_STARTER)
                                    and policy.get('starting_architecture') != 'owner-sealed-v1'):
            raise ValueError('No private publication repository is authorized for this starting architecture')
        admissions = {file.parent.name: read_record(file)
                      for file in (journal / 'rounds').glob('*/campaign-admission.json')}
        return cls(root, journal, grant['digest'], grant['plan']['revision'], policy,
                   destination, Path(policy['repository']), admissions,
                   WalletPolicy.model_validate(wallet) if (wallet := grant['plan']['spec'].get('rolling_funding')) else None)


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
        if len(value) > 24_000 or _SENSITIVE.search(value):
            raise ValueError('Publication text requires private owner review')
        value = _PROTECTED_ID.sub('[sealed reference]', _CASE_REFERENCE.sub('[development Case]', value))
        if self._endpoints:
            value = self._endpoints.sub('[benchmark entity]', value)
        self.check(value, code=False)
        # Render model-authored text as inert Markdown prose. Suppress GitHub mentions.
        return escape(value).replace('@', '&#64;').replace('![', '&#33;[')

    def check(self, value: str, *, code: bool = True) -> None:
        if ((code and (_CASE_REFERENCE.search(value) or _PROTECTED_ID.search(value) or
                       self._endpoints and self._endpoints.search(value))) or _SENSITIVE.search(value)):
            raise ValueError('Publication content requires private owner review')
        normalized = _normalize(value)
        if self.passages.intersection(_windows(normalized.split())) or any(
                f' {passage} ' in f' {normalized} ' for passage in self.exact):
            raise ValueError('Publication content overlaps private Source material')

    def commit(self, repo: Path, parent: str, candidate: str) -> None:
        if git(repo, 'rev-list', '--parents', '-n', '1', candidate).decode().split() != [candidate, parent]:
            raise ValueError('Publication candidate has a different sealed parent')
        names = git(repo, 'diff-tree', '--no-commit-id', '--no-renames', '--name-only', '-r', '-z',
                    '--diff-filter=AMT', parent, candidate, '--').decode().split('\0')
        message = git(repo, 'show', '-s', '--format=%B', candidate).decode().strip()
        if not re.fullmatch(r'RSI implementation attempt [0-9a-f]{32}', message):
            self.check(message)
        if git(repo, 'ls-tree', candidate, '--', '.github/workflows').strip():
            raise ValueError('Publication cannot trigger workflows from a candidate tree')
        for name in filter(None, names):
            self.check(name)
            mode = git(repo, 'ls-tree', candidate, '--', name).split(b' ', 1)[0]
            if mode not in (b'100644', b'100755'):
                raise ValueError('Publication requires regular text files')
            self.check(git(repo, 'show', f'{candidate}:{name}').decode())


def _normalize(value: str) -> str:
    return ' '.join(re.findall(r"[\w'-]+", value.lower()))


def _windows(words: list[str]):
    return (' '.join(words[i:i + 6]) for i in range(max(0, len(words) - 5)))


def verified_publications(campaign: Campaign, replay: dict, observatory: str) -> list[Publication]:
    """Accept only reviewed, verified admissions from the owner's replay."""
    if not re.fullmatch(r'https://rsi-observatory-production\.up\.railway\.app/rsi-observatory#[a-z0-9-]+',
                        observatory):
        raise ValueError('Supply an approved Observatory campaign link')
    if not campaign.admissions:
        return []
    snapshot = verify_snapshot(campaign.root, campaign.policy['fixed_snapshot'])
    cases = load_cases(campaign.root, snapshot)
    if not all(isinstance(case, FixedDevelopmentCase) for case in cases):
        raise ValueError('Publication requires an isolated fixed development roster')
    privacy = PublicationPrivacy(case for case in cases if isinstance(case, FixedDevelopmentCase))
    verified = _verified_admissions(campaign, replay)
    _check_ancestry(campaign, verified, privacy)
    return [_publication(campaign, replay, round_id, entry, privacy, observatory)
            for round_id, entry in sorted(verified.items(), key=lambda item: item[1]['cycle'])]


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
    identity = value_digest([campaign.digest, round_id])[:24]
    head = f'rsi/{campaign.digest}/round-{identity}'
    marker = f'<!-- pcg-rsi:{campaign.digest}:{identity} -->'
    title = f'RSI experiment · Round {entry["cycle"] + 1}'
    commitment = _commitment_text(campaign, entry, privacy)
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
    body = '\n\n'.join((marker, commitment, _outcome_text(campaign, replay, round_id, entry, privacy),
                        f'[Observatory campaign replay]({observatory})')) + '\n'
    return Publication(campaign.repository, campaign.application, campaign.policy['baseline'], head, base,
                       candidate, entry['lineage']['comparator'], title, body, marker, round_id, disclosure, entry['lineage']['parent'])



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
