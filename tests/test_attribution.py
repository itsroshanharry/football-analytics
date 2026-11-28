from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt

from faa.attribution import (
    ATTRIBUTION_GID,
    ATTRIBUTION_TEXT,
    add_attribution,
    html_attribution,
    logo_data_uri,
    logo_path,
)


def test_logo_is_bundled() -> None:
    p = logo_path()
    assert p.is_file()
    assert p.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_add_attribution_adds_text_and_logo() -> None:
    fig, _ = plt.subplots()
    add_attribution(fig)
    texts = [t for t in fig.texts if t.get_gid() == ATTRIBUTION_GID]
    logos = [a for a in fig.axes if a.get_gid() == ATTRIBUTION_GID]
    assert [t.get_text() for t in texts] == [ATTRIBUTION_TEXT]
    assert len(logos) == 1
    plt.close(fig)


def test_add_attribution_is_idempotent() -> None:
    fig, _ = plt.subplots()
    add_attribution(fig)
    add_attribution(fig, corner="bottom-left")
    assert sum(t.get_gid() == ATTRIBUTION_GID for t in fig.texts) == 1
    assert sum(a.get_gid() == ATTRIBUTION_GID for a in fig.axes) == 1
    plt.close(fig)


def test_figure_with_attribution_renders(tmp_path: Path) -> None:
    fig, ax = plt.subplots()
    ax.plot([0, 1], [0, 1])
    add_attribution(fig)
    out = tmp_path / "chart.png"
    fig.savefig(out)
    plt.close(fig)
    assert out.stat().st_size > 0


def test_html_attribution() -> None:
    html = html_attribution()
    assert ATTRIBUTION_TEXT in html
    assert logo_data_uri() in html
    assert 'alt="StatsBomb logo"' in html
