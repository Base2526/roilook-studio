from pathlib import Path
import tempfile
import unittest

from roilook.library import CharacterLibrary


class CharacterLibraryTest(unittest.TestCase):
    def test_five_demo_characters_seed_once_and_survive_reopen(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            library = CharacterLibrary(root)
            self.assertEqual(library.seed_demo_once(Path("assets/demo")), 5)
            examples = CharacterLibrary(root).list()
            self.assertEqual(len(examples), 5)
            self.assertTrue(all(Path(item["path"]).is_file() for item in examples))
            self.assertEqual(CharacterLibrary(root).seed_demo_once(Path("assets/demo")), 0)
            self.assertEqual([item["id"] for item in CharacterLibrary(root).list()], [item["id"] for item in examples])
            for item in examples:
                library.remove(item["id"])
            self.assertEqual(CharacterLibrary(root).seed_demo_once(Path("assets/demo")), 0)
            self.assertEqual(CharacterLibrary(root).list(), [])

    def test_existing_personal_character_is_not_modified_by_demo_seed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            library = CharacterLibrary(root)
            original = library.add(Path("assets/demo/portrait-2.png"), "ของฉัน", True)
            self.assertEqual(library.seed_demo_once(Path("assets/demo")), 0)
            self.assertEqual(CharacterLibrary(root).list(), [original])

    def test_ten_characters_survive_reopen_and_delete_is_scoped(self) -> None:
        source = Path("assets/demo/portrait-2.png")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            library = CharacterLibrary(root)
            ids = [library.add(source, f"แบบ {i}", True)["id"] for i in range(10)]
            self.assertEqual(len(CharacterLibrary(root).list()), 10)
            self.assertEqual(len(set(ids)), 10)
            library.remove(ids[0])
            self.assertEqual(len(CharacterLibrary(root).list()), 9)
            self.assertTrue(source.exists())

    def test_rejects_unapproved_image(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            library = CharacterLibrary(Path(directory))
            with self.assertRaisesRegex(ValueError, "สิทธิ์"):
                library.add(Path("assets/demo/portrait-2.png"), "ทดสอบ", False)

    def test_rename_and_group_increment_version_and_persist(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            library = CharacterLibrary(root)
            item = library.add(Path("assets/demo/portrait-2.png"), "เดิม", True)
            library.update(item["id"], name="ใหม่", group="ฝ่ายขาย")
            saved = CharacterLibrary(root).list()[0]
            self.assertEqual((saved["name"], saved["group"], saved["version"]), ("ใหม่", "ฝ่ายขาย", 2))


if __name__ == "__main__":
    unittest.main()
