"""Atomic snapshots on the Observatory deployment volume."""

from pathlib import Path
from tempfile import NamedTemporaryFile
import os

from .observatory_contract import PublicArchiveEntry, PublicTelemetry


class ObservatoryStore:
    """Persist one accumulating public snapshot per campaign, including terminal archives."""

    def __init__(self, directory: Path | None):
        self.directory = directory
        self.legacy: PublicTelemetry | None = None
        self.campaigns: dict[str, PublicTelemetry] = {}
        if directory is not None:
            directory.mkdir(parents=True, exist_ok=True)
            for path in directory.glob("*.json"):
                snapshot = PublicTelemetry.model_validate_json(path.read_bytes())
                if snapshot.campaign is None or path.stem != snapshot.campaign.id:
                    raise ValueError("Invalid Observatory archive identity")
                self.campaigns[path.stem] = snapshot

    def latest(self) -> PublicTelemetry | None:
        return max(self.campaigns.values(), key=lambda snapshot: (
            snapshot.campaign.started_at if snapshot.campaign else snapshot.observed_at,
            snapshot.observed_at,
        ), default=self.legacy)

    def archive(self) -> list[PublicArchiveEntry]:
        entries = [PublicArchiveEntry(id=campaign.id, started_at=campaign.started_at)
                   for snapshot in self.campaigns.values() if snapshot.state == "closed"
                   and (campaign := snapshot.campaign) is not None]
        return sorted(entries, key=lambda entry: entry.started_at, reverse=True)

    def accept(self, snapshot: PublicTelemetry) -> bool:
        campaign = snapshot.campaign
        if campaign is None:
            if self.legacy and snapshot.observed_at <= self.legacy.observed_at:
                return False
            self.legacy = snapshot
            return True

        prior = self.campaigns.get(campaign.id)
        if prior == snapshot:
            return True
        if prior and (snapshot.observed_at <= prior.observed_at or not _extends(prior, snapshot)):
            return False

        if self.directory is not None:
            self._persist(self.directory / f"{campaign.id}.json", snapshot)
        self.campaigns[campaign.id] = snapshot
        return True

    def _persist(self, path: Path, snapshot: PublicTelemetry) -> None:
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            try:
                stream.write(snapshot.model_dump_json().encode())
                stream.flush()
                os.fsync(stream.fileno())
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)


def _extends(prior: PublicTelemetry, updated: PublicTelemetry) -> bool:
    old, new = prior.campaign, updated.campaign
    assert old is not None and new is not None
    if old.started_at != new.started_at or (prior.state == "closed" and updated.state != "closed"):
        return False
    if old.baseline is not None and new.baseline != old.baseline:
        return False
    rounds = {row.id: row for row in new.rounds}
    evaluations = {item.id: item for item in new.evaluations}
    return all(evaluations.get(item.id) == item for item in old.evaluations) and all(
        (following := rounds.get(row.id)) is not None
        and (row.evaluation is None or row.evaluation == following.evaluation)
        and (row.comparator is None or row.comparator == following.comparator)
        and (not row.deltas or row.deltas == following.deltas)
        and (not row.promotion or following.promotion)
        for row in old.rounds
    )
