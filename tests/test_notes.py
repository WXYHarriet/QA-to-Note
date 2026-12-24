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

    def test_outline_growth(self):
        decorator = dict(path=["Python 内置语法","装饰器"],body="接收函数。")
        self.call(items=[decorator])
        self.assertEqual([x[1] for x in notes.scan(self.p.read_text())],[1,2])
        decorator["body"] += "从下往上应用。"
        self.call(items=[decorator,dict(path=["Python 内置语法","生成器"],body="按需迭代。"),
                         dict(path=["Python 运行机制","解释器"],body="执行程序。")])
        raw=self.p.read_text()
        self.assertEqual([x[1] for x in notes.scan(raw)],[1,2,2,1,2])
        self.assertEqual(raw.count("## 装饰器"),1)
        self.assertIn(decorator["body"],raw)

    def test_dynamic_move(self):
        self.call()
        old=self.p.read_bytes()
        move={"from":["时间","by"],"path":["英语时间表达","by"]}
        self.call("preview",[move])
        self.assertEqual(old,self.p.read_bytes())
        r=self.call(items=[move])
        text=self.p.read_text()
        self.assertNotIn("# 时间",text)
        self.assertIn(self.item["body"],text)
        self.assertEqual([e[0] for e in notes.scan(text)],[("英语时间表达",),("英语时间表达","by")])
        self.call("undo",undo=r["undo"])
        self.assertEqual(old,self.p.read_bytes())

    def test_move_protection(self):
        self.call(items=[self.item,dict(path=["作者","by"],body="作者义")])
        move={"from":["时间","by"],"path":["作者","by"]}
        with self.assertRaises(ValueError): self.call(items=[move])
        move["path"]=["时间表达","by"]
        self.p.write_text(self.p.read_text().replace("最迟","手改"))
        with self.assertRaises(ValueError): self.call(items=[move])
        self.assertIn("手改",self.p.read_text())

    def test_layout_and_legacy(self):
        single=dict(path=["解释器"],body="执行程序。")
        with self.assertRaises(ValueError): self.call(items=[single])
        self.call(items=[single],layout="custom")
        self.call(items=[{"from":["解释器"],"path":["Python 运行机制","解释器"]}])
        self.call(items=[dict(path=["语法","NumPy","reshape"],body="改变形状。")],layout="custom")
        self.assertEqual([e[1] for e in notes.scan(self.p.read_text())],[1,2,1,2,3])

    def test_preserve_manual_parent(self):
        self.p.write_text("# 时间\n\n手写说明\n")
        self.call()
        self.call(items=[{"from":["时间","by"],"path":["时间表达","by"],"body":"截止时间。"}])
        text=self.p.read_text()
        self.assertIn("# 时间\n\n手写说明",text)
        self.assertIn("截止时间。",text)

    def test_split_and_undo_five_levels(self):
        path = ["Python 内置语法", "装饰器", "叠加顺序", "缓存与日志", "只记录未命中"]
        self.call(items=[dict(path=path[:2], body="装饰器接收函数。叠加时从下往上应用。")])
        before = self.p.read_bytes()
        items = [dict(path=path[:i], body=body) for i, body in enumerate([
            "装饰器接收函数。", "叠加时从下往上应用。", "日志在外层时每次都打印。", "把缓存放在最外层。"], 2)]
        items.append(dict(path=path[:2]+["带参数的装饰器"], body="工厂返回装饰器。"))
        expected = self.call("preview",items)["text"]
        self.assertEqual(before,self.p.read_bytes())
        result = self.call(items=items)
        self.assertEqual(self.p.read_text(),expected)
        self.assertEqual([e[1] for e in notes.scan(expected)],[1,2,3,4,5,3])
        self.assertEqual(expected.count("从下往上应用"),1)
        self.assertEqual(self.call(items=items)["status"],"unchanged")
        self.call("undo",undo=result["undo"])
        self.assertEqual(before,self.p.read_bytes())

    def test_depth_limit_atomic(self):
        path = ["韩语语法","连接词尾","动作转换","语法对比","过去叙事"]
        self.call(items=[dict(path=path,body="看动作是否完成。")])
        before=self.p.read_bytes()
        for layout in ("auto","custom"):
            with self.assertRaisesRegex(ValueError,"H5"):
                self.call(items=[self.item,dict(path=path+["例句"],body="超限")],layout=layout)
            self.assertEqual(before,self.p.read_bytes())
        self.call(items=[dict(path=path,body="看动作是否完成。\n\n- 가다가 表示途中转折。")])
        self.assertEqual(max(e[1] for e in notes.scan(self.p.read_text())),5)

    def test_legacy_heading_boundaries(self):
        old = "# A\n##### B\n###### C\n手写内容\n"
        self.p.write_text(old)
        for child in ("C","D"):
            with self.assertRaisesRegex(ValueError,"H5"):
                self.call(items=[dict(path=["A","B",child],body="禁止写到 H6")])
        self.assertEqual(self.p.read_text(),old)
        self.call(items=[dict(path=["A","B"],body="补充 H5")])
        self.assertTrue(self.p.read_text().endswith("###### C\n手写内容\n"))
