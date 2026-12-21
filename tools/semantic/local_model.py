"""Portable, digest-aware local inference with content-addressed checkpoints."""
from __future__ import annotations
import hashlib
import json
import os
import tempfile
from pathlib import Path
from urllib.parse import urlparse

def json_bytes(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode("utf-8")

def digest(value):
    return hashlib.sha256(json_bytes(value)).hexdigest()

def atomic_json(path, value):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix=".checkpoint_")
    try:
        with os.fdopen(fd,"wb") as handle:
            handle.write(json_bytes(value)+b"\n")
        os.replace(tmp,path)
    finally:
        Path(tmp).unlink(missing_ok=True)

class LocalModel:
    def __init__(self,url,model,cache,expected_digest=None,context=8192):
        import requests
        parsed=urlparse(url)
        if parsed.scheme not in ("http","https") or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Supply a local Ollama HTTP URL without credentials")
        self.url=url.rstrip("/")
        self.model=model
        self.cache=Path(cache)
        self.context=context
        self.session=requests.Session()
        self.session.trust_env=False
        response=self.session.get(self.url+"/api/tags",timeout=(5,30))
        response.raise_for_status()
        installed={m["name"]:m["digest"] for m in response.json()["models"]}
        self.model_digest=installed.get(model)
        if not self.model_digest or (expected_digest and self.model_digest!=expected_digest):
            raise RuntimeError("Requested model unavailable or digest mismatch")
        self.requests=0
        self.reused=0

    def close(self):
        self.session.close()

    def chat(self,messages,limit=2048,structured=False):
        if not 0<limit<self.context:
            raise ValueError("Bad context/output limit")
        payload={"model":self.model,"stream":False,"think":False,"keep_alive":"5m",
                 "options":{"temperature":0,"num_ctx":self.context,"num_predict":limit},"messages":messages}
        if structured:payload["format"]="json"
        key=digest({"model_digest":self.model_digest,"payload":payload})
        path=self.cache/(key+".json")
        if path.is_file():
            raw=json.loads(path.read_text(encoding="utf-8"))
            self.reused+=1
        else:
            self.requests+=1
            resp=self.session.post(self.url+"/api/chat",json=payload,timeout=(5,600))
            resp.raise_for_status()
            raw=resp.json()
        if raw.get("model")!=self.model or raw.get("done") is not True or raw.get("done_reason")!="stop":
            raise RuntimeError("Inference did not finish normally")
        text=raw.get("message",{}).get("content")
        p,e=raw.get("prompt_eval_count",0),raw.get("eval_count",0)
        if not isinstance(text,str) or not text.strip() or not (0<e<limit and 0<p and p+e<self.context):
            raise RuntimeError("Empty response or inference token limit")
        if not path.is_file():atomic_json(path,raw)
        return json.loads(text) if structured else text
