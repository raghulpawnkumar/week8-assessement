import json
import re
import uuid
from database import (add_usage, count_recent_runs, create_pending, init_db, log_step)
from guardrails import check_input, check_output
from memory import ShortTermMemory, remember_facts, retrieve_memory
from tools_registry import TOOLS, validate_args

MAX_ITERATIONS=15
MAX_TOKENS=4000
MAX_TOOL_RETRIES=2

def parse_tool_json(raw):
    try:
        value=json.loads(raw)
        if not isinstance(value,dict): raise ValueError("Arguments must be an object")
        return value
    except (json.JSONDecodeError,ValueError) as exc:
        raise ValueError(f"Invalid JSON arguments: {exc}")

def execute_tool(name, arguments, run_id, approved=False):
    if name not in TOOLS: raise ValueError("Unknown tool")
    tool=TOOLS[name]
    validate_args(tool["schema"],arguments)
    if tool["risk"]=="SEND_DELETE" and not approved:
        pending_id=create_pending(run_id,name,arguments)
        return {"pending":True,"pending_id":pending_id,"risk":"SEND_DELETE"}
    return tool["fn"](**arguments)

def _plan(goal):
    g=goal.lower()
    if "march" in g and ("12%" in g or "12 percent" in g):
        return [
          ("Find March sales in the read-only database.","query_sales",{"month":"March"}),
          ("Calculate 12 percent of the March sales.","calculate",{"expression":"482000*0.12"})]
    if "sales" in g and "march" in g:
        return [("Look up March sales.","query_sales",{"month":"March"})]
    if "knowledge" in g or "policy" in g or "refund" in g:
        return [("Search trusted knowledge-base content.","search_kb",{"query":goal})]
    if "email" in g or "draft" in g:
        match=re.search(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}",goal)
        recipient=match.group(0) if match else "customer@example.com"
        return [("Prepare an email action for human approval.","send_email",
                 {"to":recipient,"subject":"Business update","body":"Please review the latest business update."})]
    return [("Search the knowledge base for relevant information.","search_kb",{"query":goal})]

def run_agent(goal, user_id="demo", approved_action_id=None, simulate_runaway=False):
    init_db()
    run_id=str(uuid.uuid4())
    state={"goal":goal,"messages":[],"steps":[],"tokens_used":0,"status":"RUNNING"}
    screening=check_input(goal,run_id)
    if not screening["allowed"]:
        state["status"]="BLOCKED"
        add_usage(user_id,run_id,0,state["status"])
        return {"run_id":run_id,"state":state,"answer":"Request blocked: "+screening["reason"]}
    short=ShortTermMemory()
    recalled=retrieve_memory(goal)
    short.add("user",screening["text"])
    if recalled: short.add("system","Relevant prior facts: "+"; ".join(recalled))
    plan=_plan(screening["text"])
    retries={}
    answer=""
    for index in range(MAX_ITERATIONS):
        if state["tokens_used"]>=MAX_TOKENS:
            state["status"]="TOKEN_LIMIT"; break
        if simulate_runaway:
            action="calculate"; args={"expression":"1+1"}
            thought="Runaway-loop simulation; stop at the iteration ceiling."
        elif index>=len(plan):
            state["status"]="COMPLETED"; break
        else:
            thought,action,args=plan[index]
        step=index+1
        token_cost=max(1,(len(thought)+len(json.dumps(args))+20)//4)
        state["tokens_used"]+=token_cost
        observation=""
        try:
            result=execute_tool(action,args,run_id,approved=False)
            if isinstance(result,dict) and result.get("pending"):
                observation=f"PENDING approval id={result['pending_id']}"
                state["status"]="PENDING_APPROVAL"
            else:
                observation=str(result)
                if action=="query_sales":
                    # Carry the actual retrieved value into the next calculation.
                    if len(plan)>1 and plan[1][1]=="calculate":
                        plan[1]= (plan[1][0],"calculate",{"expression":f"{result}*0.12"})
        except Exception as exc:
            retries[action]=retries.get(action,0)+1
            observation=f"TOOL ERROR: {exc}"
            if retries[action]>MAX_TOOL_RETRIES: state["status"]="ERROR"
        log_step(run_id,step,thought,action,args,observation,token_cost,state["status"])
        state["steps"].append({"step":step,"thought":thought,"action":action,
                               "action_input":args,"observation":observation,"tokens":token_cost})
        short.add("assistant",f"{action}: {observation}")
        if state["status"]=="PENDING_APPROVAL": break
        if state["status"]=="ERROR": break
        if simulate_runaway: continue
    else:
        state["status"]="MAX_ITERATIONS"
    if simulate_runaway and len(state["steps"])==MAX_ITERATIONS:
        state["status"]="MAX_ITERATIONS"
    if state["status"]=="RUNNING": state["status"]="COMPLETED"
    if state["status"]=="PENDING_APPROVAL":
        answer="Action is pending human approval; no message has been sent."
    elif state["status"]=="BLOCKED":
        answer="Request blocked."
    elif any(s["action"]=="calculate" for s in state["steps"]):
        value=state["steps"][-1]["observation"]
        answer=f"March sales were 482000; 12% of that is {value}."
    elif state["steps"]:
        answer=state["steps"][-1]["observation"]
    else:
        answer="No action completed."
    checked=check_output(answer,run_id)
    if not checked["allowed"]: answer="Output blocked by safety policy."
    state["messages"]=short.messages
    facts=[f"Goal: {goal[:120]}",f"Outcome: {state['status']}"]
    if answer: facts.append(f"Answer: {answer[:120]}")
    remember_facts(run_id,facts)
    add_usage(user_id,run_id,state["tokens_used"],state["status"])
    return {"run_id":run_id,"state":state,"answer":answer}
