#!/usr/bin/env python3
"""Source-grounded extraction from captured Instagram screenshots and HTML.

Does not invoke the legacy email or scraper pipeline, which may have other consumers.
"""
from __future__ import annotations
import argparse
import json
import os
import sys
from pathlib import Path
from collections import Counter
from datetime import datetime,timezone

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from tools.semantic.local_model import LocalModel,atomic_json
from tools.semantic.prompt_catalog import process_post,load_mongo
from tools.vision.visual_evidence import discover,group_geometry,transcribe,html_evidence

def append(path,row):
    with path.open("a",encoding="utf-8") as handle:
        handle.write(json.dumps(row,ensure_ascii=False)+"\n")

def parse_bounds(path):
    if not path:return {},set()
    raw=json.loads(path.read_text(encoding="utf-8"))
    skipped=set()
    if "records" in raw:
        bounds={}
        for r in raw["records"]:
            identity=f'{r["post_id"]}__p{r["page"]:02d}__visual'
            if r.get("route")=="excluded_unavailable_or_restricted":skipped.add(r["post_id"])
            elif "media_bounds" in r:bounds[identity]=r["media_bounds"]
        return bounds,skipped
    if not isinstance(raw,dict):raise ValueError("Bounds file must be a mapping")
    return raw,skipped

def run(args,model):
    groups=discover(args.input_dir)
    if args.post_id:
        missing=set(args.post_id)-set(groups)
        if missing:raise ValueError(f"Unknown post IDs: {sorted(missing)}")
        groups={k:v for k,v in groups.items() if k in args.post_id}
    if args.max_posts:groups=dict(list(groups.items())[:args.max_posts])
    if not groups:raise ValueError("No matching screenshot or HTML source groups")
    overrides,excluded=parse_bounds(args.bounds_manifest)
    run_id=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    run=args.output_dir/run_id
    run.mkdir(parents=True,exist_ok=False)
    files={name:run/(name+".jsonl") for name in ("source_evidence","source_inventory","boundary_proposals","source_partitions","review","mongo_ready_prompts")}
    for path in files.values():path.touch()
    counts=Counter(); docs=[]
    def review(event):
        counts["review_events"]+=1
        counts["review_"+event["event"]]+=1
        append(files["review"],event)
    for i,(post,group) in enumerate(groups.items(),1):
        evidence=[]; published=None; images=group["images"]
        counts["source_groups"]+=1
        counts["screenshots_seen"]+=len(images)
        if post in excluded:
            review({"event":"explicitly_excluded_source","post_id":post})
            append(files["source_inventory"],{"post_id":post,"status":"excluded","images":[str(r["path"]) for r in images]})
            counts["excluded_groups"]+=1
            continue
        totals={r["total"] for r in images}
        actual={r["page"] for r in images}
        if images and (len(totals)!=1 or actual!=set(range(1,max(totals)+1))):
            review({"event":"incomplete_carousel","post_id":post,"pages":sorted(actual),"declared_totals":sorted(totals)})
        try:
            geometry=group_geometry(images,args.crop_mode,overrides)
        except Exception as exc:
            counts["technical_failures"]+=1
            review({"event":"geometry_failed","post_id":post,"error":str(exc)})
            geometry={}
        for item in images:
            key=f'{post}__p{item["page"]:02d}__visual'
            try:
                box,method=geometry[key]
                ev,provenance=transcribe(model,item,box,method)
                append(files["source_inventory"],{"evidence_id":key,"status":"transcribed" if ev else "no_text",**provenance})
                counts["screenshots_transcribed"]+=1
                if ev:evidence.append(ev)
            except Exception as exc:
                counts["technical_failures"]+=1
                review({"event":"transcription_failed","id":key,"error":str(exc)})
                append(files["source_inventory"],{"evidence_id":key,"status":"failed","path":str(item["path"])})
        if group["html"]:
            try:
                ev,published=html_evidence(post,group["html"])
                if ev:evidence.append(ev)
                append(files["source_inventory"],{"post_id":post,"channel":"html","status":"text_present" if ev else "no_text","path":str(group["html"]),"publication_date":published})
            except Exception as exc:
                counts["technical_failures"]+=1
                review({"event":"html_failed","post_id":post,"error":str(exc)})
        for ev in evidence:append(files["source_evidence"],ev)
        counts["evidence_units"]+=len(evidence)
        if evidence:
            try:
                found,partitions,events,boundaries=process_post(model,evidence,post,published,args.max_source_chars)
                for d in found:append(files["mongo_ready_prompts"],d)
                docs.extend(found)
                for p in partitions:append(files["source_partitions"],p)
                for b in boundaries:append(files["boundary_proposals"],b)
                for ev in events:review(ev)
            except Exception as exc:
                counts["technical_failures"]+=1
                review({"event":"source_processing_failed","post_id":post,"error":str(exc)})
        print(f"[{i:03d}/{len(groups)}] {post} | candidate total {len(docs)} | review events {counts['review_events']}",flush=True)
    counts["candidates"]=len(docs)
    mongo=None
    if args.write_mongo:
        from pymongo import MongoClient
        if os.getenv("PROMPT_EXTRACTOR_MONGO_DB","prompt_extractor")!="prompt_extractor" or os.getenv("PROMPT_EXTRACTOR_MONGO_COLLECTION","prompt_library")!="prompt_library":
            raise RuntimeError("Instagram v2 only writes to prompt_extractor.prompt_library")
        with MongoClient(os.getenv("PROMPT_EXTRACTOR_MONGO_URI","mongodb://127.0.0.1:27017"),serverSelectionTimeoutMS=5000) as client:
            collection=client["prompt_extractor"]["prompt_library"]
            collection.create_index("prompt_unique_id",unique=True)
            before=collection.count_documents({})
            mongo=load_mongo(docs,collection,review)
            mongo.update(before=before,after=collection.count_documents({}))
            if mongo["after"]!=before+mongo["inserted"]:raise RuntimeError("MongoDB count changed concurrently")
    summary={"run_directory":str(run),"input_dir":str(args.input_dir),"model":model.model,"model_digest":model.model_digest,
             **dict(counts),"new_ai_requests":model.requests,"cached_ai_responses":model.reused,
             "candidate_quality":"source-grounded; semantic completeness and visual fidelity not independently verified",
             "mongodb":mongo,"status":"completed_with_technical_failures" if counts["technical_failures"] else "completed_pending_quality_review"}
    atomic_json(run/"summary.json",summary)
    print(json.dumps(summary,indent=2,ensure_ascii=False))
    return summary

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir",type=Path,default=ROOT/"data/instagram")
    parser.add_argument("--output-dir",type=Path,default=ROOT/"data/instagram/v2")
    parser.add_argument("--ollama-url",default=os.getenv("PROMPT_EXTRACTOR_OLLAMA_URL","http://127.0.0.1:11434"))
    parser.add_argument("--model",default=os.getenv("PROMPT_EXTRACTOR_OLLAMA_MODEL","qwen3.5:9b"))
    parser.add_argument("--model-digest")
    parser.add_argument("--context",type=int,default=8192)
    parser.add_argument("--max-source-chars",type=int,default=12000)
    parser.add_argument("--crop-mode",choices=("auto","full"),default="auto")
    parser.add_argument("--bounds-manifest",type=Path)
    parser.add_argument("--post-id",action="append")
    parser.add_argument("--max-posts",type=int)
    parser.add_argument("--write-mongo",action="store_true",help="Insert source-grounded provisional candidates; default is file staging only.")
    args=parser.parse_args()
    if args.context<4096 or args.max_source_chars<=0 or (args.max_posts is not None and args.max_posts<=0):
        parser.error("Invalid context/source limit")
    model=LocalModel(args.ollama_url,args.model,args.output_dir/"cache",args.model_digest,args.context)
    try:summary=run(args,model)
    finally:model.close()
    return int(bool(summary.get("technical_failures")))

if __name__=="__main__":
    raise SystemExit(main())
