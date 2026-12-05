"""Generate the final masthead's vector QR code."""

from pathlib import Path

import segno

HERE = Path(__file__).resolve().parent
LANDING_URL = "https://private-client-graph-production.up.railway.app/"


if __name__ == "__main__":
    qr = segno.make(LANDING_URL, error="M", micro=False)
    qr.save(HERE / "pcg-qr.svg", border=4, dark="#ffffff", light="#173f31",
            omitsize=True, title="Explore PCG")
