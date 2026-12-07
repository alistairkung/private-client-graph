"""Follow an authorized RSI study and publish its admitted work as private draft PRs."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from time import sleep

from private_client_graph.research.coordinator.rsi_publication import (
    Campaign, Publication, publication_reconciliation, with_recovered_measurements,
)
from private_client_graph.research.coordinator.authority import open_grant
from private_client_graph.rsi.git_store import git


class PublicationError(RuntimeError):
    """Keep provider records and transport credentials out of operational messages."""


def _command(arguments: list[str], *, cwd: Path | None = None, data: str | None = None,
             env: dict[str, str] | None = None) -> str:
    process = subprocess.run(arguments, cwd=cwd, env=env, input=data, text=True,
                             capture_output=True, timeout=150, check=False)
    if process.returncode:
        raise PublicationError(f'{arguments[0]} could not complete the publication operation')
    return process.stdout


def _owner_environment() -> dict[str, str]:
    return {name: value for name, value in os.environ.items()
            if not name.startswith(('GIT_', 'GH_DEBUG', 'DEEPSEEK_', 'OPENROUTER_', 'OPEN_ROUTER_', 'ANTHROPIC_'))}


def replay_campaign(campaign: Campaign, execution: Path) -> dict:
    """Recheck native proof in the clean checked-out execution revision, without provider credentials."""
    return _native_replay(campaign.root, execution, campaign.revision)


def _native_replay(root: Path, execution: Path, revision: str) -> dict:
    if (git(execution, 'rev-parse', 'HEAD').decode().strip() != revision
            or git(execution, 'status', '--porcelain').strip()):
        raise ValueError('Publication requires the clean, exact RSI execution revision')
    python = execution / '.venv/bin/python'
    env = {name: os.environ[name] for name in ('PATH', 'HOME', 'LANG') if name in os.environ}
    return json.loads(_command([str(python), '-I', '-m', 'private_client_graph.research.coordinator',
                                '--root', str(root), 'verify'], cwd=execution, env=env))


class GitHubPublication:
    def __init__(self, owner_env: dict[str, str]):
        self.env = owner_env

    def _api(self, path: str, method: str = 'GET', payload: dict | None = None):
        command = ['gh', 'api', '--hostname', 'github.com', '--method', method, path]
        if payload is not None:
            command.extend(('--input', '-'))
        return json.loads(_command(command, data=json.dumps(payload) if payload is not None else None, env=self.env))

    def _branch_sha(self, url: str, branch: str) -> str | None:
        ref = f'refs/heads/{branch}'
        line = _command(['git', 'ls-remote', '--refs', url, ref], env=self.env).strip()
        if not line:
            return None
        sha, returned = line.split()
        if returned != ref:
            raise PublicationError('Unexpected GitHub branch identity')
        return sha

    def _branch(self, temporary: Path, url: str, name: str, sha: str) -> None:
        current = self._branch_sha(url, name)
        if current == sha:
            return
        if current is not None:
            raise PublicationError('The dedicated research branch differs from its immutable seal')
        ref = f'refs/heads/{name}'
        _command(['git', '-c', 'core.hooksPath=/dev/null', 'push',
                  f'--force-with-lease={ref}:', url, f'{sha}:{ref}'], cwd=temporary, env=self.env)

    def publish(self, record: Publication) -> str:
        endpoint = f'repos/{record.repository}'
        owner = record.repository.split('/')[0]
        repository = self._api(endpoint)
        if repository['full_name'] != record.repository or not repository['private']:
            raise PublicationError('The research destination must be its authorized private application repository')
        workflows = self._api(f'{endpoint}/actions/workflows')
        if workflows['total_count'] != 0:
            raise PublicationError('The private application destination must have no registered workflows')
        seal = self._api(f'{endpoint}/git/commits/{record.starting_commit}')
        if seal['sha'] != record.starting_commit:
            raise PublicationError('The private repository does not contain the sealed starting architecture')
        url = f'git@github.com:{record.repository}.git'
        with TemporaryDirectory(prefix='rsi-publication-') as work:
            # Transfer objects through a disposable trusted Git repository. Candidate Git
            # configuration, hooks and credentials are never used together.
            temporary = Path(work)
            git(temporary, 'init', '--bare', '--quiet')
            git(temporary, 'fetch', '--no-tags', '--no-write-fetch-head', str(record.application),
                record.candidate, record.comparator)
            self._branch(temporary, url, record.base, record.comparator)
            self._branch(temporary, url, record.head, record.candidate)
        return self._pull_request(endpoint, owner, record)

    def _pull_request(self, endpoint: str, owner: str, record: Publication) -> str:
        # '+' is excluded by the round identifier contract. Slash/colon are accepted
        # by GitHub as a literal owner-qualified head query.
        from urllib.parse import urlencode

        query = urlencode({'state': 'all', 'head': f'{owner}:{record.head}'})
        existing = self._api(f'{endpoint}/pulls?{query}')
        if not existing:
            created = self._api(f'{endpoint}/pulls', 'POST',
                                dict(title=record.title, body=record.body, head=record.head,
                                     base=record.base, draft=True))
            self._check_pr(record, created)
            return str(created['html_url'])
        if len(existing) != 1:
            raise PublicationError('Multiple pull requests claim the dedicated research head')
        current = existing[0]
        self._check_pr(record, current)
        if (current['body'] or '').rstrip() != record.body.rstrip():
            self._api(f'{endpoint}/pulls/{current["number"]}', 'PATCH', {'body': record.body})
        return str(current['html_url'])

    @staticmethod
    def _check_pr(record: Publication, current: dict) -> None:
        if (current['head']['ref'] != record.head or current['head']['sha'] != record.candidate
                or current['base']['ref'] != record.base or current['base']['sha'] != record.comparator
                or current['head']['repo']['full_name'] != record.repository
                or current['base']['repo']['full_name'] != record.repository
                or record.marker not in (current['body'] or '') or not current.get('draft')):
            raise PublicationError('Existing pull request differs from the sealed draft publication')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path, help='Original authorized study root')
    parser.add_argument('--execution', required=True, type=Path, help='Trusted exact RSI source and virtualenv')
    parser.add_argument('--observatory', required=True, help='Public Observatory campaign replay URL')
    parser.add_argument('--watch', action='store_true', help='Resume pending publications after live journal events')
    parser.add_argument('--preview', action='store_true', help='Check replay and privacy without contacting GitHub')
    parser.add_argument('--recovery-root', type=Path, help='Separate owner-authorized retained measurement custody')
    parser.add_argument('--recovery-execution', type=Path, help='Trusted exact retained-measurement execution checkout')
    parser.add_argument('--reviewed-disclosures', type=Path, help='Owner-private exact disclosure approvals')
    args = parser.parse_args()
    if bool(args.recovery_root) != bool(args.recovery_execution) or (args.recovery_root and args.watch):
        parser.error('Provide both retained measurement paths for a one-time replay-verified publication')
    root = args.root.resolve(strict=True)
    execution = args.execution.resolve(strict=True)
    recovery = None
    if args.recovery_root:
        recovery_root = args.recovery_root.resolve(strict=True)
        owner, _ = open_grant(recovery_root)
        recovery = _native_replay(recovery_root, args.recovery_execution.resolve(strict=True), owner.revision)
    publisher = GitHubPublication(_owner_environment())
    approvals = {}
    if args.reviewed_disclosures:
        path = args.reviewed_disclosures
        if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
            parser.error('Disclosure approvals require an owner-only regular file')
        approvals = json.loads(path.read_text())
    emitted: dict[str, str] = {}
    # Keep the publisher outside native campaign locks, with a separate local owner lock.
    lock = root.parent / f'.{root.name}-github-publication.lock'
    with lock.open('a') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        while True:
            try:
                campaign = Campaign.capture(root)
                if (campaign.admissions or campaign.attempt_jobs
                        or (campaign.journal / 'terminal.json').is_file()):
                    replay = replay_campaign(campaign, execution)
                    records, reconciliation = publication_reconciliation(campaign, replay, args.observatory)
                    if recovery is not None:
                        records = with_recovered_measurements(records, campaign, recovery)
                    blocked: set[str] = set()
                    retry_pending = False
                    if args.reviewed_disclosures:
                        path = args.reviewed_disclosures
                        if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
                            parser.error('Disclosure approvals require an owner-only regular file')
                        approvals = json.loads(path.read_text())
                    for status in reconciliation:
                        if args.preview or status['status'] != 'publishable':
                            print(json.dumps(status), flush=True)
                    for record in records:
                        if args.preview:
                            print(json.dumps({'repository': record.repository, 'candidate': record.candidate,
                                              'comparator': record.comparator, 'round': record.round_id,
                                              'attempt': record.attempt_id,
                                              'disclosure_review': record.disclosure_digest}), flush=True)
                        elif (record.parent in blocked or record.comparator in blocked
                              or record.disclosure_digest is not None
                              and approvals.get(record.candidate) != record.disclosure_digest):
                            blocked.add(record.candidate)
                            print(json.dumps({'attempt': record.attempt_id or record.round_id,
                                              'status': 'quarantined',
                                              'reason': 'Exact candidate and ancestry disclosure approval is required.'}),
                                  flush=True)
                        elif emitted.get(record.head) != record.body:
                            try:
                                url = publisher.publish(record)
                            except (PublicationError, OSError, subprocess.SubprocessError) as error:
                                retry_pending = True
                                blocked.add(record.candidate)
                                print(json.dumps({'attempt': record.attempt_id or record.round_id,
                                                  'status': 'deferred',
                                                  'reason': f'Transient GitHub publication error ({type(error).__name__}).'}),
                                      flush=True)
                                continue
                            print(json.dumps({'round': record.round_id, 'candidate': record.candidate,
                                              'attempt': record.attempt_id, 'status': 'published', 'url': url}),
                                  flush=True)
                            emitted[record.head] = record.body
                        else:
                            print(json.dumps({'attempt': record.attempt_id or record.round_id,
                                              'status': 'published',
                                              'reason': 'Idempotent retry found the current draft.'}), flush=True)
                    if replay['status'].get('terminal'):
                        latest = Campaign.capture(root)
                        unchanged = (latest.admissions == campaign.admissions
                                     and latest.attempt_jobs
                                     == campaign.attempt_jobs)
                        if not unchanged:
                            continue
                        if not retry_pending:
                            return
                        if not args.watch:
                            return
                if not args.watch:
                    return
            except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError, PublicationError) as error:
                if not args.watch:
                    parser.exit(2, f'Research publication skipped ({type(error).__name__}): {error}\n'
                                if isinstance(error, PublicationError) else
                                f'Research publication skipped ({type(error).__name__}). Check the owner-side records.\n')
                print(f'Research publication deferred ({type(error).__name__}).', flush=True)
            sleep(15)


if __name__ == '__main__':
    main()
