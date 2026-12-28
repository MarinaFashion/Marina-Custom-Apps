import ast,sys,json,datetime,types
from pathlib import Path
from types import SimpleNamespace as N
root=Path(__file__).resolve().parents[2] / "marina_custom_apps/design_management/clean_milestones"
class R(dict):
    __getattr__=dict.get
    __setattr__=dict.__setitem__
def fail(msg):raise ValueError(msg)
prefix="marina_custom_apps.design_management."
for name in ("clean_milestones.evidence","clean_milestones.tech_pack_matching","discussion_activity"):
    sys.modules[prefix+name]=types.ModuleType(name)
sys.modules[prefix+"clean_milestones.evidence"].required_document=lambda *a,**k:a[3] if a[3]=="OK" else fail("missing")
sys.modules[prefix+"clean_milestones.tech_pack_matching"].designer_file=None
sys.modules[prefix+"discussion_activity"].milestone_completed=lambda *a:None
frappe=N(whitelist=lambda **kw:lambda fn:fn,session=N(user="actor"),throw=fail,get_doc=lambda *a:R(document_type="Report",attachment="/files/ok"),db=N(set_value=lambda *a,**kw:None))
def load(file,fn):
    tree=ast.parse((root/file).read_text())
    exec(compile(ast.Module([n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==fn],[]),file,"exec"),globals())
load("service.py","advance")
service=N(advance=advance)
load("api.py","advance_step")
now_datetime=datetime.datetime.now
getdate=lambda x:x.date()
_design=lambda x:R(name=x)
_lock_design=lambda x:None
_role_user=lambda *a:"next"
_next_allowed=lambda *a:[dict(step="Completed",responsible_module_role="role",custody_role="role",requires_evidence=True,evidence_type="Report")]
_activate=lambda *a,**kw:[]
configured_steps=lambda x:x
events=[]
_event=lambda *a,**kw:events.append(kw)
for flag,doc,denied,ok in [(0,None,0,0),(0,"BAD",0,0),(0,"OK",0,1),(1,None,0,1),(1,"OK",0,0),(1,None,1,0),(2,None,0,0)]:
    row=R(name="X",plan_entry="P",design_code="D",status="Ready",step_entered_on=now_datetime(),due_date="2026",evidence_file="prior")
    plan=R(name="P",design_code="D",activated_execution="X",plan_state="Active",workflow_snapshot_json='{"steps":[]}')
    frappe.db.get_value=lambda dt,*a,**kw:row if dt.endswith("Execution") else plan
    _authorize=lambda *a,**kw:fail("denied") if denied else None
    events.clear()
    try:advance_step("D","X","Completed",evidence_document=doc,no_evidence_required=flag)
    except ValueError:assert not ok and not events
    else:
        assert ok and row.evidence_file==("prior" if flag else "/files/ok")
        assert events[0]["actor"]=="actor" and bool(events[0]["reason"])==bool(flag)
print("7 API completion scenarios passed")
