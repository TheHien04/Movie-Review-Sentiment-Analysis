"""Unit checks for the pinned Cornell full-review archive reader."""
from __future__ import annotations

import io
import tarfile
from pathlib import Path

import pytest

from scripts.evaluate_cornell_full_reviews import length_summary, read_cornell_archive


def write_tar(path: Path, members: list[tuple[str, bytes]]) -> None:
    with tarfile.open(path, mode="w:gz") as archive:
        for name, payload in members:
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))


def test_read_cornell_archive_parses_labels_and_document_lines(tmp_path):
    archive = tmp_path / "reviews.tar.gz"
    write_tar(
        archive,
        [
            ("txt_sentoken/neg/cv000_1.txt", b"poor acting\nweak ending\n"),
            ("txt_sentoken/pos/cv001_2.txt", b"great film\nmemorable score\n"),
            ("README.txt", b"ignored non-review file"),
        ],
    )

    texts, labels, filenames = read_cornell_archive(archive)

    assert texts == ["poor acting weak ending", "great film memorable score"]
    assert labels.tolist() == [0, 1]
    assert filenames == ["txt_sentoken/neg/cv000_1.txt", "txt_sentoken/pos/cv001_2.txt"]
    assert length_summary(texts) == {
        "minimum_words": 4,
        "median_words": 4,
        "p90_words": 4,
        "maximum_words": 4,
    }


def test_read_cornell_archive_rejects_archive_without_labeled_documents(tmp_path):
    archive = tmp_path / "reviews.tar.gz"
    write_tar(archive, [("README.txt", b"not the labeled corpus")])

    with pytest.raises(SystemExit, match="No pos/neg review documents"):
        read_cornell_archive(archive)
