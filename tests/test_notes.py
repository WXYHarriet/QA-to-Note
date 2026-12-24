import unittest
import tempfile
import os
import sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'qa-to-note/scripts'))
import notes


class Notebook(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        self.p = Path("课/英语.md")
        self.p.parent.mkdir()
        self.item = dict(path=["时间","by"],body="最迟在指定时间完成。")

    def call(self, action="apply", items=None, **args):
        if action in ("preview","apply"):
            args.setdefault("version",notes.digest(notes.read(self.p)))
            args["items"] = items or [self.item]
        result = notes.execute(action,str(self.p),args)
        if "undo" in result:
            self.addCleanup(notes.receipt(result["undo"]).unlink,missing_ok=True)
        return result

    def test_dialogue(self):
        self.assertEqual(self.call("read")["version"],"new")
        self.call("preview")
        self.assertFalse(self.p.exists())
        a=self.call()
        b=self.call(items=[dict(self.item,rename="by 与 until",body="截止与持续。")])
        self.item.update(path=["时间","by 与 until"],body="截止与持续。")
        stamp=self.p.stat().st_mtime_ns
        self.assertEqual(self.call()["status"],"unchanged")
        self.assertEqual(stamp,self.p.stat().st_mtime_ns)
        prev=self.p.read_bytes()
        self.item.update(body="截止与持续。\n\nSend it by Friday.")
        c=self.call()
        self.assertEqual(self.p.read_text().count("## "),1)
        self.call("undo",undo=c["undo"])
        self.assertEqual(self.p.read_bytes(),prev)
        self.call("undo",undo=b["undo"])
        self.call("undo",undo=a["undo"])
        self.assertFalse(self.p.exists())

    def test_manual(self):
        raw=b"# A\r\n## B\r\nmanual\r\n```\r\n# code\r\n```\r\n## C\r\nend"
        self.p.write_bytes(raw)
        items=[dict(path=["A","B"],body="增补"),dict(path=["A","D"],body="举例")]
        a=self.call(items=items)
        self.assertTrue(self.p.read_bytes().startswith(raw.split(b"## C")[0]))
        self.assertEqual(self.call(items=items)["status"],"unchanged")
        self.call("undo",undo=a["undo"])
        self.assertEqual(self.p.read_bytes(),raw)

    def test_conflict(self):
        a=self.call()
        self.p.write_text(self.p.read_text().replace("最迟","手改"))
        old=self.p.read_bytes()
        with self.assertRaises(ValueError): self.call("undo",undo=a["undo"])
        with self.assertRaises(ValueError): self.call(version=a["version"])
        with self.assertRaises(ValueError): self.call()
        self.assertEqual(old,self.p.read_bytes())

    def test_guard(self):
        for name in ("../bad.md","/tmp/out.md","x.txt"):
            with self.assertRaises(ValueError): notes.target(name)
        Path("link").symlink_to("课")
        with self.assertRaises(ValueError): notes.target("link/z.md")
        self.p.write_text("# 时间\n# 时间\n")
        with self.assertRaises(ValueError): self.call()
        self.p.write_text("old")
        with patch("notes.os.replace",side_effect=OSError("interrupted")):
            with self.assertRaises(OSError): self.call()
        self.p.chmod(0o444)
        with self.assertRaises(ValueError): self.call()
        self.assertEqual(self.p.read_text(),"old")

    def test_domains(self):
        for topic,title,body in [
            ("城镇史","人口增长","铁路通车与工厂扩招同期发生，无法确定主因。"),
            ("文学","空椅子","可以暗示缺席，不能断定人物离世。"),
            ("烹饪","煎蘑菇","单层铺开，锅小则分批。"),
            ("摄影","光圈","相同条件下，光圈越大，景深越浅。"),
            ("Python","dict.get","```python\n# example\nconfig.get('timeout',30)\n```")]:
            self.p=Path(topic+".md")
            row=dict(path=[topic,title],body=body)
            for i in range(4):
                out=self.call(items=[dict(row,body=body+("\n补充。" if i else ""))])
                self.assertEqual(out["status"],"saved" if i<2 else "unchanged")
            self.assertEqual(len(notes.scan(self.p.read_text())),2)
            self.assertIn(body,self.p.read_text())
