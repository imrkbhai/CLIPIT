import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from agentbhai.catalog import catalog, install_icm_tools, install_personas, run_icm_script
from agentbhai.personas import BUILT_IN, get_persona
from agentbhai.workspace import WorkspaceError, initialize


class BundledLibraryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = TemporaryDirectory()
        self.root = initialize(Path(self.temp.name) / "ws")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_every_bundled_persona_is_listed_and_searchable(self) -> None:
        everything = catalog()
        self.assertGreater(len([e for e in everything if e.source == "agency"]), 200)
        self.assertGreater(len([e for e in everything if e.source == "ecc"]), 60)
        self.assertEqual(len({e.id for e in everything}), len(everything))
        self.assertIn("ecc/architect", [e.id for e in catalog("ecc", "architect")])

    def test_install_by_id_and_division_then_use_as_persona(self) -> None:
        installed = install_personas(self.root, ["ecc/architect"], division="testing")

        self.assertIn("architect", installed)
        self.assertGreater(len(installed), 3)
        self.assertTrue(get_persona(self.root, "architect").instructions)
        self.assertEqual(install_personas(self.root, ["ecc/architect"]), [])
        with self.assertRaisesRegex(WorkspaceError, "No catalog persona"):
            install_personas(self.root, ["agency/does-not-exist"])

    def test_lean_engineer_uses_bundled_ponytail_prompt(self) -> None:
        instructions = BUILT_IN["lean-engineer"].instructions
        self.assertTrue(instructions.startswith("# Ponytail"))
        self.assertNotIn("argument-hint", instructions)

    def test_icm_link_checker_runs_against_workspace(self) -> None:
        install_icm_tools(self.root)
        (self.root / "notes" / "a.md").write_text("# A\n\nSee [missing](nope.md).\n", encoding="utf-8")

        result = subprocess.run([sys.executable, "-I", str(self.root / "_tools" / "links.py")],
                                cwd=self.root, capture_output=True, text=True, encoding="utf-8")

        self.assertEqual(result.returncode, 1)
        self.assertIn("nope.md", result.stdout + result.stderr)
        self.assertTrue((self.root / "_templates" / "icm" / "stage-CONTEXT.md").is_file())
        with self.assertRaisesRegex(WorkspaceError, "Unknown ICM script"):
            run_icm_script(self.root, "nope", [])

    def test_icm_command_accepts_workspace_after_script_name(self) -> None:
        from agentbhai.cli import main

        self.assertEqual(main(["icm", "index", "notes", "--workspace", str(self.root)]), 0)
        self.assertTrue((self.root / "notes" / "_index.md").is_file())

    def test_reference_lists_become_searchable_sources(self) -> None:
        from agentbhai.catalog import add_reference, list_references
        from agentbhai.workspace import search

        self.assertEqual([n for n, _ in list_references()], ["build-your-own-x", "free-for-dev"])
        add_reference(self.root, "build-your-own-x")

        hits = search(self.root, "build your own shell")
        self.assertTrue(hits and all(h.path == "sources/build-your-own-x.md" for h in hits))
        with self.assertRaisesRegex(WorkspaceError, "Already in the workspace"):
            add_reference(self.root, "build-your-own-x")
        with self.assertRaisesRegex(WorkspaceError, "Unknown reference"):
            add_reference(self.root, "nope")


if __name__ == "__main__":
    unittest.main()
