import ast
import json
import operator
import sqlite3
from database import connect
from guardrails import safe_kb_search

MAX_EXPRESSION_LENGTH=120
OPS={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,
     ast.Div:operator.truediv,ast.Pow:operator.pow,ast.USub:operator.neg,
     ast.UAdd:operator.pos,ast.Mod:operator.mod}

def safe_calculate(expression):
    if not isinstance(expression,str) or len(expression)>MAX_EXPRESSION_LENGTH:
        raise ValueError("Invalid expression length")
    tree=ast.parse(expression,mode="eval")
    def visit(node):
        if isinstance(node,ast.Expression): return visit(node.body)
        if isinstance(node,ast.Constant) and type(node.value) in (int,float): return node.value
        if isinstance(node,ast.BinOp) and type(node.op) in OPS:
            left,right=visit(node.left),visit(node.right)
            if isinstance(node.op,ast.Pow) and abs(right)>8: raise ValueError("Exponent too large")
            return OPS[type(node.op)](left,right)
        if isinstance(node,ast.UnaryOp) and type(node.op) in OPS: return OPS[type(node.op)](visit(node.operand))
        raise ValueError("Only basic arithmetic is allowed")
    result=visit(tree)
    if abs(result)>1e15: raise ValueError("Result too large")
    return result

def query_sales(month):
    # Parameterised read-only query.
    with connect() as con:
        con.execute("PRAGMA query_only=ON")
        row=con.execute("SELECT amount FROM sales WHERE month=?",(month.title(),)).fetchone()
    if not row: raise ValueError(f"No sales found for {month}")
    return row["amount"]

def draft_email(to,subject,body):
    # Mock draft only; this function never sends an email.
    return {"drafted":True,"to":"[RECIPIENT_REDACTED]","subject":subject,
            "body_preview":body[:160],"sent":False}

def update_crm_mock(customer_id, field, value):
    return {"updated":True,"customer_id":customer_id,"field":field,"value":value,"mock":True}

TOOLS={
 "query_sales":{"fn":query_sales,"risk":"READ","schema":{"type":"object","properties":{"month":{"type":"string"}},"required":["month"],"additionalProperties":False}},
 "search_kb":{"fn":safe_kb_search,"risk":"READ","schema":{"type":"object","properties":{"query":{"type":"string"}},"required":["query"],"additionalProperties":False}},
 "calculate":{"fn":safe_calculate,"risk":"READ","schema":{"type":"object","properties":{"expression":{"type":"string"}},"required":["expression"],"additionalProperties":False}},
 "draft_email":{"fn":draft_email,"risk":"WRITE","schema":{"type":"object","properties":{"to":{"type":"string"},"subject":{"type":"string"},"body":{"type":"string"}},"required":["to","subject","body"],"additionalProperties":False}},
 "send_email":{"fn":draft_email,"risk":"SEND_DELETE","schema":{"type":"object","properties":{"to":{"type":"string"},"subject":{"type":"string"},"body":{"type":"string"}},"required":["to","subject","body"],"additionalProperties":False}},
 "update_crm":{"fn":update_crm_mock,"risk":"SEND_DELETE","schema":{"type":"object","properties":{"customer_id":{"type":"string"},"field":{"type":"string"},"value":{"type":"string"}},"required":["customer_id","field","value"],"additionalProperties":False}}
}

def validate_args(schema,args):
    if not isinstance(args,dict): raise ValueError("Tool arguments must be a JSON object")
    try:
        # Validate JSON serialisability and schema essentials without external dependency.
        json.dumps(args)
    except (TypeError,ValueError): raise ValueError("Invalid JSON arguments")
    if schema.get("additionalProperties") is False and set(args)-set(schema["properties"]):
        raise ValueError("Unexpected tool argument")
    for key in schema.get("required",[]):
        if key not in args: raise ValueError(f"Missing argument: {key}")
    for key,value in args.items():
        if key in schema["properties"] and schema["properties"][key]["type"]=="string" and not isinstance(value,str):
            raise ValueError(f"{key} must be a string")
