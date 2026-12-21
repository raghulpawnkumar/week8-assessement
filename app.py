from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from agent import run_agent
from database import (get_steps, get_usage, init_db, list_pending, get_pending,
                      resolve_pending, log_step)
import json

app=FastAPI(title="Week 8 Business Operations Agent",version="1.0")
init_db()

class GoalRequest(BaseModel):
    goal:str=Field(min_length=1,max_length=2000)
    user_id:str="demo"

@app.get("/",response_class=HTMLResponse)
def home():
    return (Path(__file__).parent/"static"/"index.html").read_text(encoding="utf-8")

@app.post("/run")
def run(req:GoalRequest):
    from database import count_recent_runs
    if count_recent_runs(req.user_id)>=5:
        raise HTTPException(status_code=429,detail="Maximum 5 runs per user per hour")
    return run_agent(req.goal,req.user_id)

@app.get("/pending-actions")
def pending_actions():
    return list_pending()

@app.post("/pending-actions/{action_id}/approve")
def approve(action_id:str):
    item=get_pending(action_id)
    if not item or item["status"]!="PENDING": raise HTTPException(404,"Pending action not found")
    args=json.loads(item["arguments"])
    from agent import execute_tool
    result=execute_tool(item["tool"],args,item["run_id"],approved=True)
    resolve_pending(action_id,"APPROVED")
    log_step(item["run_id"],999,"Human approved pending action",item["tool"],args,result,0,"APPROVED")
    return {"status":"APPROVED","result":result}

@app.post("/pending-actions/{action_id}/reject")
def reject(action_id:str):
    item=get_pending(action_id)
    if not item or item["status"]!="PENDING": raise HTTPException(404,"Pending action not found")
    resolve_pending(action_id,"REJECTED")
    log_step(item["run_id"],999,"Human rejected pending action",item["tool"],json.loads(item["arguments"]),"Not sent; rejected by human",0,"REJECTED")
    return {"status":"REJECTED","message":"Agent reports not sent"}

@app.get("/runs/{run_id}")
def run_audit(run_id:str):
    steps=get_steps(run_id)
    if not steps: raise HTTPException(404,"Run not found")
    return {"run_id":run_id,"steps":steps}

@app.get("/usage")
def usage(user_id:str|None=None):
    return {"usage":get_usage(user_id)}
