import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from types import SimpleNamespace
from collections import defaultdict

from PIL import Image,ImageDraw
from tools.semantic import source_span_rules as S,source_grounded as G
from tools.semantic.prompt_catalog import process_post,load_mongo
from tools.vision.visual_evidence import discover,html_evidence,group_geometry
from pipelines.run_pipeline_instagram_v2 import run

def ev(page,text):
    return S.make_evidence("test","visual",page,text,{})

def suggestion(n,text,title="Reusable prompt"):
    return {"fragments":[{"segment":n,"text":text}],"prompt_title":title,
            "prompt_type":"Learning_Aid","target_engine":["all_models"],"output_modality":["chat"]}

class FakeModel:
    model="test-model"
    model_digest="mock-digest"
    context=8192
    requests=0
    reused=0
    def chat(self,messages,limit=2048,structured=False):
        self.requests+=1
        if not structured:
            return 'Title\nPrompt:\n"Write a report with three sections."'
        data=json.loads(messages[-1]["content"])
        if "segments" in data:
            # Deliberately wrong segment reference; exact quote can be uniquely relinked.
            goal="Explain quantum mechanics with three analogies."
            if any(goal in s["text"] and s["eligible"] for s in data["segments"]):
                return {"prompts":[suggestion(999,goal),suggestion(1,"Fabricated unsupported body.")]}
            return {"prompts":[]}
        return {"items":[{"i":n,"prompt_title":"Structured report","prompt_type":"Learning_Aid",
                          "target_engine":["all_models"],"output_modality":["text"],"carousel_title":None}
                         for n,_ in enumerate(data["items"],1)]}

class MemoryCollection:
    def __init__(self):self.docs={}
    def find(self,query):
        return [v for v in self.docs.values() if all(v.get(k)==val for k,val in query.items())]
    def find_one(self,query):
        return next(iter(self.find(query)),None)
    def update_one(self,query,update,upsert):
        identity=query["prompt_unique_id"]
        if identity in self.docs:return SimpleNamespace(acknowledged=True,upserted_id=None)
        self.docs[identity]=dict(update["$setOnInsert"])
        return SimpleNamespace(acknowledged=True,upserted_id=identity)

class GroundedTests(unittest.TestCase):
    def test_exact_whitespace(self):
        self.assertEqual(G.locate("Write a\nreport.","Write a report."),(0,15))
    def test_invented_text(self):
        with self.assertRaises(ValueError):G.locate("Write a report.","Write an excellent report.")
    def test_duplicate_quote_ambiguous(self):
        with self.assertRaises(ValueError):G.locate("Write it. Write it.","Write it.")
    def test_relink(self):
        units=G.segments([ev(1,"Header"),ev(2,"Explain quantum mechanics with three analogies.")],defaultdict(list),set())
        item=suggestion(1,"Explain quantum mechanics with three analogies.")
        fixed=G.relink(item,units)
        self.assertEqual(fixed["fragments"][0]["segment"],2)
        self.assertEqual(item["fragments"][0]["segment"],1)
    def test_excluded_context_not_relinked(self):
        r=ev(1,"Write a report.")
        units=G.segments([r,ev(2,"Write a report.")],defaultdict(list),{r["evidence_id"]})
        with self.assertRaises(ValueError):G.relink(suggestion(1,"Write a report."),units)
    def test_multi_page(self):
        units=G.segments([ev(1,"Build a project plan."),ev(2,"Return the work as a table.")],defaultdict(list),set())
        item={"fragments":[{"segment":1,"text":"Build a project plan."},{"segment":2,"text":"Return the work as a table."}]}
        body,parts=G.grounded(item,units)
        self.assertEqual(body,"Build a project plan.\nReturn the work as a table.")
        self.assertEqual(len(parts),2)
    def test_nonconsecutive(self):
        units=G.segments([ev(1,"Build a project plan."),ev(3,"Return the work as a table.")],defaultdict(list),set())
        item={"fragments":[{"segment":1,"text":"Build a project plan."},{"segment":2,"text":"Return the work as a table."}]}
        with self.assertRaises(ValueError):G.grounded(item,units)
    def test_short_explicit_instruction(self):
        units=G.segments([ev(1,"Write a haiku.")],defaultdict(list),set())
        self.assertEqual(G.grounded(suggestion(1,"Write a haiku."),units)[0],"Write a haiku.")
    def test_metadata_unproven_engine(self):
        m=G.metadata({"prompt_title":"Cat","prompt_type":"Image_Generation","target_engine":["midjourney"]},"Create a cat.","")
        self.assertEqual(m["target_engine"],["all_models"])
    def test_model_residual_and_replay(self):
        src=[ev(1,'Prompt:\n"Write a report with three sections."'),
             ev(2,"A useful prompt\nExplain quantum mechanics with three analogies.")]
        docs,parts,review,_=process_post(FakeModel(),src,"test",None)
        self.assertEqual(len(docs),2)
        self.assertEqual(docs[1]["prompt_text_clean"],"Explain quantum mechanics with three analogies.")
        self.assertTrue(any(r["event"]=="rejected_proposal" for r in review))
        for r,p in zip(src,parts):
            self.assertEqual("".join(x["text"] for x in p["coverage"]),r["source_text"])
    def test_repeat_occurrences_same_page(self):
        # Same body on two non-overlapping source spans should stay two occurrences.
        body='"Write a report with three sections."'
        src=[ev(1,"Prompt:\n"+body+"\nPrompt:\n"+body)]
        docs,_,_,_=process_post(FakeModel(),src,"test",None)
        self.assertEqual(len(docs),2)
        self.assertNotEqual(docs[0]["prompt_unique_id"],docs[1]["prompt_unique_id"])
        c=MemoryCollection()
        self.assertEqual(load_mongo(docs,c,lambda e:None)["inserted"],2)
        self.assertEqual(load_mongo(docs,c,lambda e:None)["inserted"],0)
    def test_separate_carousels_keep_same_prompt(self):
        docs,_,_,_=process_post(FakeModel(),[ev(1,'Prompt:\n"Write a report with three sections."')],"test",None)
        other=S.make_evidence("other","visual",1,'Prompt:\n"Write a report with three sections."',{})
        docs2,_,_,_=process_post(FakeModel(),[other],"other",None)
        c=MemoryCollection()
        self.assertEqual(load_mongo(docs+docs2,c,lambda e:None)["inserted"],2)

class VisualTests(unittest.TestCase):
    def test_geometry_consensus_and_full_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"screenshots"/"demo"
            root.mkdir(parents=True)
            for i in [1,2]:
                im=Image.new("RGB",(320,260),"black")
                ImageDraw.Draw(im).rectangle((50,40,220,229),fill="white")
                im.save(root/f"demo_slide_{i:02d}_of_02.png")
            images=discover(Path(d))["demo"]["images"]
            one=group_geometry(images[:1])
            self.assertEqual(next(iter(one.values())),((0,0,320,260),"full_frame"))
            both=group_geometry(images)
            for box,method in both.values():
                self.assertEqual(method,"group_consensus")
                self.assertTrue(box[0]<=50 and box[1]<=40 and box[2]>220 and box[3]>229)
    def test_discovery_duplicate_page(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)/"screenshots"
            folder.mkdir()
            for name in ("test.png","test_slide_01_of_02.png"):
                (folder/name).touch()
            with self.assertRaises(ValueError):discover(Path(d))
    def test_html_meta(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/"x.html"
            f.write_text('<meta property="og:description" content="Write &amp; edit a report."><meta property="article:published_time" content="2026-04-28T15:00:00Z">')
            e,p=html_evidence("x",f)
            self.assertEqual(e["source_text"],"Write & edit a report.")
            self.assertEqual(p,"2026-04-28")
    def test_pipeline_mocked_end_to_end(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/"screenshots").mkdir()
            (root/"html").mkdir()
            Image.new("RGB",(320,260),"white").save(root/"screenshots/demo.png")
            (root/"html/demo.html").write_text('<meta property="og:description" content="Caption.">')
            args=Namespace(input_dir=root,output_dir=root/"output",post_id=None,max_posts=None,bounds_manifest=None,crop_mode="full",max_source_chars=12000,write_mongo=False)
            result=run(args,FakeModel())
            self.assertEqual(result["source_groups"],1)
            self.assertEqual(result["candidates"],1)
            self.assertIsNone(result["mongodb"])
            ready=Path(result["run_directory"])/"mongo_ready_prompts.jsonl"
            self.assertEqual(len(ready.read_text().splitlines()),1)

if __name__=="__main__":unittest.main()
