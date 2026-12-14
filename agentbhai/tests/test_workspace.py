from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from agentbhai.workspace import (
    WorkspaceError,
    add_source,
    create_note,
    initialize,
    rebuild_index,
    search,
)


class WorkspaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = TemporaryDirectory()
        self.root = Path(self.temp.name) / "workspace"
        initialize(self.root)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_source_search_returns_exact_path_and_line(self) -> None:
        source = Path(self.temp.name) / "research.txt"
        source.write_text("First line\nLocal retrieval uses relevant passages.\n", encoding="utf-8")
        added = add_source(self.root, source)

        hits = search(self.root, "local retrieval")

        self.assertEqual(added, self.root / "sources" / "research.txt")
        self.assertEqual([(hit.path, hit.line) for hit in hits], [("sources/research.txt", 2)])

    def test_rejects_duplicate_sources_and_unsupported_files(self) -> None:
        source = Path(self.temp.name) / "notes.md"
        source.write_text("Valid text", encoding="utf-8")
        add_source(self.root, source)
        with self.assertRaisesRegex(WorkspaceError, "already exists"):
            add_source(self.root, source)
        unsupported = Path(self.temp.name) / "image.png"
        unsupported.write_bytes(b"not a text file")
        with self.assertRaisesRegex(WorkspaceError, "Only .md"):
            add_source(self.root, unsupported)

    def test_note_and_generated_index_are_plain_files(self) -> None:
        note = create_note(self.root, "Local model setup", "Use a locally hosted model.")
        index = rebuild_index(self.root)

        self.assertTrue(note.is_file())
        self.assertIn("[Local Model Setup](notes/local-model-setup.md)", index.read_text(encoding="utf-8"))

    def test_initialization_preserves_existing_workspace_files(self) -> None:
        entry = self.root / "AGENTS.md"
        entry.write_text("Owner customizations", encoding="utf-8")

        initialize(self.root)

        self.assertEqual(entry.read_text(encoding="utf-8"), "Owner customizations")


if __name__ == "__main__":
    unittest.main()
