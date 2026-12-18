"""Whole-system check: every screen opens and every rule still works.
Run before every push:  python system/tests/test_all.py   (ends with "ALL OK").
Uses a throwaway SQLite database with made-up data; never touches the live one."""
import os, re, sys, tempfile
_DB = os.path.join(tempfile.mkdtemp(), "t.db")
os.environ["DATABASE_URL"] = "sqlite:///" + _DB
os.environ.pop("RENDER", None)
os.environ.setdefault("UPLOAD_DIR", os.path.join(os.path.dirname(_DB), "uploads"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from app import create_app, db
from app.models import User, TimeEntry
from datetime import date, timedelta
app=create_app(); app.config["WTF_CSRF_ENABLED"]=False
# the live app recomputes Galaxy figures after each sync; this test writes Galaxy rows
# directly, so forget the cached figures after every save (as a sync would).
from sqlalchemy import event as _ev; from app import galaxy as _gx
_clear_gx = lambda s: _gx._CACHE.clear()
_ev.listen(db.session, "after_commit", _clear_gx)
c=app.test_client()
def ok(r, label):
    assert r.status_code in (200,302), (label, r.status_code, r.data[:3000])
    return r
ok(c.post("/login",data={"phone":"0791234567","password":"12345678"}),"login")
ok(c.post("/staff/employee",data={"name":"تجربة","phone":"0790000001","branch":"Pharmacity","role":"staff","kind":"أساسي","rate":"2.5"}),"add")
ok(c.post("/staff/employee",data={"name":"بديل١","phone":"0790000002","branch":"H2O","role":"staff","kind":"بديل","rate":"2"}),"add2")
r=ok(c.get("/s/PCSettings"),"settings"); h=r.data.decode()
m=re.search(r'wa.me/(\d+)\?text=[^"]*join/([\w-]+)', h); print("wa", m.group(1), m.group(2)[:5])
ok(c.get("/s/PCSettings?sec=hol"),"hol")
ok(c.post("/staff/holiday",data={"day":date.today().replace(day=1).isoformat(),"name":"عيد"}),"addhol")
with app.app_context():
    u=User.query.filter_by(phone="0790000001").first(); uid=u.id
    sub=User.query.filter_by(phone="0790000002").first().id
ws=(date.today()-timedelta(days=(date.today().weekday()-5)%7))
for i in range(7):
    ok(c.post("/staff/shift",data={"w":ws.isoformat(),"day":(ws+timedelta(i)).isoformat(),"slot":"Pharmacity A","user_id":uid,"start":"08:00","end":"16:00"}),"shift")
r=ok(c.get("/s/PCStaff?w="+ws.isoformat()),"pcstaff"); assert "تجربة" in r.data.decode()
ok(c.post("/staff/shift",data={"w":(ws+timedelta(7)).isoformat(),"copy":"1"}),"copy")
# staff joins
c2=app.test_client()
r=ok(c2.get("/join/"+m.group(2)),"joinget"); assert "أهلاً" in r.data.decode()
ok(c2.post("/join/"+m.group(2),data={"password":"abcdef","password2":"abcdef"}),"join")
for n in ["Staff","StaffShifts","StaffPay","StaffNotes","StaffRequest","StaffSupply"]:
    r=ok(c2.get("/s/"+n),n)
ok(c2.post("/staff/me",data={"act":"in","time":"08:00","back":"Staff"}),"in")
ok(c2.post("/staff/me",data={"act":"out","time":"17:30","back":"Staff"}),"out")
ok(c2.post("/staff/me",data={"act":"request","kind":"withdraw","amount":"10","back":"StaffPay"}),"wd")
ok(c2.post("/staff/me",data={"act":"request","kind":"leave","day":(ws+timedelta(8)).isoformat(),"other_user":sub,"back":"StaffShifts"}),"leave")
ok(c2.post("/staff/me",data={"act":"item","name":"Panadol","qty":"2","urgent":"1","back":"StaffRequest"}),"item")
ok(c2.post("/staff/note",data={"target_kind":"admin","text":"الثلاجة","back":"StaffNotes"}),"note")
ok(c.post("/staff/note",data={"target_kind":"user","target":uid,"text":"اهلا","back":"PCStaff","tab":"notes"}),"anote")
with app.app_context():
    e=TimeEntry.query.first(); tid=e.id
    from app.models import StaffRequest, StaffNote
    rq=[r.id for r in StaffRequest.query.all()]
ok(c.post("/staff/decide",data={"time_id":tid,"ok":"1"}),"approve")
for i in rq: ok(c.post("/staff/decide",data={"req_id":i,"ok":"1"}),"dec")
ok(c.post("/staff/adjust",data={"user_id":uid,"day":date.today().replace(day=1).isoformat(),"amount":"5","note":"مكافأة","m":""}),"adj")
for t in ["shifts","pay","items","notes"]:
    r=ok(c.get("/s/PCStaff?tab="+t),t)
h=c.get("/s/PCStaff?tab=pay").data.decode()
print(re.sub(r"\s+"," ",re.sub("<[^>]+>"," ",h[h.find("تجربة"):h.find("تجربة")+900]))[:300])
h=c2.get("/s/StaffPay").data.decode(); print("pay staff:", re.search(r'font-size:30px;font-weight:700">([^<]*)',h).group(1))
ok(c2.get("/s/StaffNotes"),"notes2")
with app.app_context():
    n=StaffNote.query.filter_by(target_kind="user").first().id
ok(c2.post("/staff/note/read",data={"id":n}),"read")
print(c.get("/api/stock/123").json)
from app.models import GalaxyRow
with app.app_context():
    db.session.add(GalaxyRow(source_table="MEDICINE_CARD",row_key="900",data={"MEDICINE_NO":"900","TRADE_NAME":"Vichy Test 50ml","PRODUCT_SPEC_CODE":"6","TAPE_NO":"1","PILLS_NO":"1","PUBLIC_PRICE":"12"}))
    db.session.add(GalaxyRow(source_table="CHAIN_MED_INVENTORY",row_key="r1",data={"MEDICINE_NO":"900","EXPIRE_DATE":(date.today()+timedelta(days=60)).isoformat(),"MEDICINE_PLACE_CODE":"1","COST_CENTER":"0","QTY":"5","QTY_TYPE":"1"}))
    db.session.commit()
for n in ["Main","PCMarketing"]:
    r=ok(c.get("/s/"+n),n)
h=c.get("/s/PCMarketing").data.decode(); assert "Vichy Test" in h
m=re.search(r'name="pick" value="([^"]+)"',h).group(1)
ok(c.post("/offers/save",data={"approve":"1","pick":m,"pct|"+m:"30"}),"approve")
h=c.get("/s/PCMarketing?tab=on").data.decode(); assert "30٪" in h
h=c.get("/s/Main").data.decode(); print(re.findall(r'>(\d+)</span>',h))
print(c2.get("/api/stock/900").json)
print("MK OK")
for q in ["","?r=stmt&a=1","?r=ret","?r=exp","?r=chq&s=صادر"]:
    ok(c.get("/s/PCReports"+q),"rep"+q)
print("REP OK")
import io
with app.app_context():
    db.session.add(GalaxyRow(source_table="MEDICINE_CARD",row_key="901",data={"MEDICINE_NO":"901","TRADE_NAME":"Biogenesis Ashwagandha 30 Tab","PRODUCT_SPEC_CODE":"1","TAPE_NO":"1","PILLS_NO":"20","MED_AGENT_NO":"5"}))
    db.session.add(GalaxyRow(source_table="SALES_SUMMARY",row_key="s1",data={"MEDICINE_NO":"901","COST_CENTER":"0","SALES_TYPE":"1","Q30":"10","Q180":"30","Q365":"60"}))
    db.session.commit()
# Real warehouse PDFs are not kept in the (public) repo: set H2O_TEST_PDFS to their
# folder to test reading them; otherwise two small made-up lists are loaded.
P=os.environ.get("H2O_TEST_PDFS", "")
if P and os.path.exists(os.path.join(P, "الحوت.pdf")):
    r=c.post("/lists/upload",data={"wh":"","files":[(open(os.path.join(P,"الحوت.pdf"),"rb"),"الحوت.pdf"),(open(os.path.join(P,"ترقوميا.pdf"),"rb"),"ترقوميا.pdf")]},content_type="multipart/form-data",follow_redirects=True)
else:
    from app.models import PriceList, PriceRow
    with app.app_context():
        for wh, rows in (("الحوت", [("H1", "PANADOL EXTRA 24 TAB", "2027-05", "", 0, 1.9)]),
                         ("ترقوميا", [("T1", "BioGenesis ashwaganda", "2028-05", "5+4,10+10", 0, 4.8)])):
            pl = PriceList(wh=wh, filename=wh + ".pdf", rows=len(rows), by="test"); db.session.add(pl); db.session.flush()
            for code, nm, ex, bo, dc, pr in rows:
                db.session.add(PriceRow(list_id=pl.id, wh=wh, code=code, name=nm, exp=ex, bonus=bo, disc=dc, price=pr, unit=pr))
        db.session.commit()
h=ok(c.get("/s/PCLists"),"lists").data.decode(); print(re.sub(r"\s+"," ",re.sub("<[^>]+>"," ",h[h.find("<tbody"):h.find("<tbody")+700]))[:300])
h=ok(c.get("/s/PCMatching"),"match").data.decode()
rows=re.findall(r'name="row" value="(\d+)"><input type="hidden" name="no" value="(\w+)"',h); print("sugg",len(rows), re.sub(r"\s+"," ",re.sub("<[^>]+>"," ",h[h.find("<tbody"):h.find("<tbody")+500]))[:250])
if rows: ok(c.post("/match/decide",data={"row":rows[0][0],"no":rows[0][1],"ok":"1"}),"decide")
if rows:   # decision fixes the cached suggestions in place (no 10-second recompute)
    from app import matching as _m
    with app.test_request_context():
        assert all(v[0]==_m._stamp() for v in _m._CACHE.values()) and _m._CACHE
    assert 'name="row" value="%s"' % rows[0][0] not in c.get("/s/PCMatching").data.decode()
from app import pricelists as _pl
_raw = "    CODE   ITEM   EXP. DATE QTY / BO. DISC % PRICE\n    47272 * OSTEOHELP     COMPLET     60CAPS  M  30/11/2028   NET     9.050\n    47063  VALUPACK     EFF  VIT  C + ZINC       30/11/2028 5   /   1      15%     4.642\n"
assert [r["name"] for r in _pl.parse_text(_raw, "", "ألوان قوس قزح")[1]] == ["OSTEOHELP COMPLET 60CAPS M", "VALUPACK EFF VIT C + ZINC"]
_raw2 = "   75219 Lindacin 1%  Topical  Solution  50  mL         4 % 01/05/27 4 1   9 +  3      45 %  3.970\n"
assert _pl.parse_text(_raw2, "", "ابن خلدون")[1][0]["name"] == "Lindacin 1% Topical Solution 50 mL"
with app.app_context():
    assert _m.resolve_wh("قوس") == "ألوان قوس قزح" and _m.resolve_wh("الخليل") == "الخليل" and _m.resolve_wh("") is None
ok(c.post("/lists/reread"),"reread")
from app.routes import sync as _sy
_sy._WARM["t"].join(); _m._CACHE.clear(); _sy.warm_later(app, 0); _sy._WARM["t"].join()
assert len(_m._CACHE) >= 1, "warm-up filled the matching cache"
assert 'list="whl"' in c.get("/s/PCLists").data.decode() and 'list="agl"' in c.get("/s/PCLists").data.decode()
h=ok(c.get("/s/PCOrders"),"orders").data.decode(); i=h.find("Biogenesis"); print(re.sub(r"\s+"," ",re.sub("<[^>]+>"," ",h[i:i+900]))[:200])
print("LISTS OK")
h=c.get("/s/PCOrders").data.decode()
m=re.search(r'name="no" value="901"><input type="hidden" name="name" value="[^"]*"><input type="hidden" name="row" value="(\d+)"',h); print("form",m.groups())
ok(c.post("/orders/add",data={"no":"901","qty":"5","row":m.group(1)}),"add")
ok(c.post("/orders/rep",data={"wh":"ترقوميا","phone":"0790000009"}),"rep")
h=ok(c.get("/s/PCOrders?tab=orders"),"orders").data.decode(); assert "0790000009" in h and "أكّد وأرسل" in h
for t in ["transfer","new"]: ok(c.get("/s/PCOrders?tab="+t),t)
r=c.post("/orders/send",data={"wh":"ترقوميا","wa":"1"}); assert r.headers["Location"].startswith("https://wa.me/962790000009?text="), r.headers.get("Location")
h=c.get("/s/PCOrders?tab=orders").data.decode(); assert "الطلبيات المؤكدة" in h and "بالطريق" in h, h[:300]
ok(c.post("/orders/remark",data={"key":"x|1","state":"saved","agent":"5","text":"t: كمية"}),"remark")
# new warehouse -> template flow
ok(c.post("/lists/wh",data={"name":"تجربة"}),"addwh")
ok(c.post("/lists/wh",data={"name":"تجربة","agent_no":"5"}),"linkwh")
from app import matching as M
import pymupdf as _fz, io as _io
_doc=_fz.open(); _pg=_doc.new_page(width=600,height=300)
for _y,_cells in ((40,("Code","Item name","Exp","Price","Bonus")),(70,("1234","Panadol Extra 24 Tab","12/2028","2.150","10+1","20+3")),(100,("5678","Vitamin C 1000 Tab","05/2029","3.400",""))):
    for _x,_t in zip((30,90,300,380,460,515),_cells): _pg.insert_text((_x,_y),_t,fontsize=10)
_pdf=_doc.tobytes()
r=c.post("/lists/upload",data={"wh":"تجربة","files":(_io.BytesIO(_pdf),"x.pdf")},content_type="multipart/form-data")
assert "tpl=" in r.headers["Location"], r.headers["Location"]      # new warehouse: mark its columns first
h=ok(c.get("/s/PCLists?tpl=تجربة"),"tpl").data.decode(); assert "/lists/page/" in h and "PW=600" in h, h[h.find("حدود"):][:300]
assert c.get("/lists/page/تجربة").data[:4]==b"\x89PNG"
# limits dragged with the mouse on the page (x in PDF units)
r=c.post("/lists/template",data={"wh":"تجربة","cut_code":"25,80","cut_name":"85,290","cut_exp":"295,370","cut_price":"375,450","cut_bonus":"455,500","cut_bonus2":"501,560"},follow_redirects=True).data.decode()
import re as _r; _m=_r.findall(r"تجربة[^<]{0,120}",r); assert "انقرا 2 صنف" in r, _m
with app.app_context():
    from app.models import PriceRow as _PR
    _x=_PR.query.filter_by(wh="تجربة",code="1234").first(); assert (_x.name,_x.bonus,_x.exp,_x.price)==("Panadol Extra 24 Tab","10+1,20+3","2028-12",2.15),(_x.name,_x.bonus,_x.exp)
    assert M.reread_all()>=1 and _PR.query.filter_by(wh="تجربة").count()==2   # re-read uses the saved PDF
ok(c.post("/lists/wh",data={"name":"تجربة","active":"0"}),"offwh")

print("ORDERS OK")
from app.models import Cheque
with app.app_context():
    db.session.add(Cheque(number="100",agent_no="5",amount=50,due_date=date.today(),kind="مطبوع",status="صادر")); db.session.commit()
for n in ["Admin","AdminStatement?a=5","AdminReturns","AdminOrders","AdminCheques","AdminStaff"]:
    ok(c.get("/s/"+n),n)
h=c.get("/s/AdminCheques").data.decode(); cid=re.search(r'name="id" value="(\d+)"',h).group(1)
r=ok(c.post("/cheques/save",data={"id":cid,"status":"مصروف","mobile":"1"}),"pay"); print(r.headers.get("Location"))
print("ADMIN OK")
with app.app_context():
    db.session.add(GalaxyRow(source_table="INSURANCE_COMP_DEFINITION",row_key="7",data={"INSURANCE_COMP_CODE":"7","INSURANCE_COMP_NAME_A":"مدنت"}))
    db.session.add(GalaxyRow(source_table="BENIFICIARY_COMP_DEFINITION",row_key="70",data={"BENIF_COMP_NO":"70","BENIF_COMP_NAME_A":"نقابة","INSURANCE_COMP_CODE":"7"}))
    for i,(dt,tot,part) in enumerate([("2026-08-03",100,10),("2026-11-05",51.26,1.025)]):
        db.session.add(GalaxyRow(source_table="INSURANCE_FORMS",row_key="M|%d|%s"%(i,dt),data={"SRC":"M","SERIAL_NO":str(i),"SALES_DATE":dt,"BENIF_COMP_NO":"70","MEDICINE_FORM_NO":str(500+i),"CARD_NO":"33","PATIENT_NAME":"مريض","TOTAL_INVOICE":str(tot),"AGENT_PAID_VALUE":str(part),"REMAIN_VALUE":str(part),"TOTAL_DISCOUNT":str(tot-part)}))
    db.session.commit()
ok(c.get("/s/PCInsurance"),"ins0")
h=ok(c.get("/s/PCInsurance?c=7"),"ins").data.decode(); assert "متأخرة" in h
ok(c.post("/insurance/save",data={"c":"7","act":"pay","amount":"90","day":date.today().isoformat()}),"pay")
h=c.get("/s/PCInsurance?c=7&tab=pay").data.decode(); print(re.sub(r"\s+"," ",re.sub("<[^>]+>"," ",h[h.find("<tbody"):h.find("<tbody")+400]))[:150])
h=c.get("/s/PCInsurance?c=7").data.decode()
k=re.search(r'name="form" value="([^"]+)"',h).group(1)
ok(c.post("/insurance/save",data={"c":"7","form":k,"state":"objection"}),"obj")
ok(c.get("/s/PCInsurance?c=7&tab=obj"),"objtab"); ok(c.get("/s/AdminInsurance"),"admins")
print("INS OK")
ok(c2.get("/s/Community"),"comm")
from app.models import Topic
with app.app_context(): tid=Topic.query.first().id
ok(c2.post("/community/save",data={"act":"msg","t":tid,"text":"وصلت ناقصة"}),"msg")
h=ok(c.get("/s/Community"),"commA").data.decode(); assert "وصلت ناقصة" in h and "class=\"wa-c\"" in h, "unread"
h=ok(c.get("/s/Chat?t=%s"%tid),"chat").data.decode(); assert "وصلت ناقصة" in h
h=c.get("/s/Community").data.decode(); assert "class=\"wa-c\"" not in h, "read"
from app.models import ChatMessage
with app.app_context(): mid=ChatMessage.query.first().id
ok(c.post("/community/save",data={"act":"msg","t":tid,"text":"المندوب بيبعت","reply_to":str(mid)}),"reply")
h=c2.get("/s/Chat?t=%s"%tid).data.decode(); assert "class=\"wa-q\"" in h and "✓✓" in h
assert c.get("/community/last/%s"%tid).json>=mid+1
ok(c2.post("/community/save",data={"act":"del","id":mid}),"del")
h=c2.get("/s/Chat?t=%s"%tid).data.decode(); assert "انحذفت" in h
h=ok(c2.get("/s/Community?q=المندوب"),"search").data.decode(); assert "المندوب بيبعت" in h
ok(c.get("/s/PCSettings"),"setemp"); ok(c.get("/s/PCSettings?sec=chat"),"setchat")
from app.models import User
with app.app_context(): sid_u=db.session.get(ChatMessage,mid).user_id
ok(c.post("/staff/employee",data={"id":sid_u,"def_slot":"H2O A","grp_sent":"1","grp":[str(tid)]}),"emp")
with app.app_context():
    assert User.query.get(sid_u).def_slot=="H2O A"
    ts=Topic.query.order_by(Topic.id).all(); print([(t.id,t.members) for t in ts])
    assert all(str(sid_u) not in (t.members or "") for t in ts if t.id!=tid)
h=c2.get("/s/Community").data.decode(); assert h.count('class="wa-g')==1, h.count('class="wa-g')
print("COMM OK")
with app.app_context():
    db.session.add(GalaxyRow(source_table="MEDICINE_AGENT",row_key="5",data={"MED_AGENT_NO":"5","MED_AGENT_NAME":"مورد تجربة"})); db.session.commit()
ok(c2.get("/s/Staff"),"staffhome")
ok(c2.post("/supplier/note",data={"a":"5","kind":"بونص","text":"وصل ناقص","back":"Staff"}),"note")
h=ok(c.get("/s/AdminNotes?a=5"),"an").data.decode(); assert "وصل ناقص" in h
ok(c.get("/s/AdminDamaged?a=5"),"ad"); ok(c.get("/s/Admin"),"adm2")
print("NOTES OK")
ok(c.post("/staff/task",data={"slot":"Pharmacity A","text":"حرارة الثلاجة"}),"task")
ok(c.get("/s/PCSettings?sec=tasks"),"tasks")
from app.models import ShiftTask
with app.app_context(): t=ShiftTask.query.first().id
h=c2.get("/s/Staff").data.decode(); assert "حرارة الثلاجة" in h
ok(c2.post("/staff/task",data={"act":"tick","id":t}),"tick")
assert "checked" in c2.get("/s/Staff").data.decode().split("حرارة الثلاجة")[0][-400:]
print("TASKS OK")
with app.test_client() as c2:
    c2.post("/login",data={"phone":"0791234567","password":"12345678"})
    for u in ["/s/PCInsurance?c=7&tab=obj","/s/PCReports?r=ret","/s/PCReports?r=stmt","/s/PCSuppliers"]:
        r=c2.get(u); assert r.status_code==200,(u,r.status_code); h=r.data.decode()
        assert "h2oPrint" in h or "PCSuppliers" in u, u
        print(u, "h2oPrint" in h)
print("PRINT OK")
with app.app_context():
    from app.models import GalaxyRow as G
    for no,nm in [("11","ب مورد"),("12","أ مورد"),("13","ج مورد")]:
        db.session.merge(G(source_table="MEDICINE_AGENT",row_key=no,data={"MED_AGENT_NO":no,"MED_AGENT_NAME":nm}))
        db.session.merge(G(source_table="PURCHASE_INVOICE",row_key="i"+no,data={"MED_AGENT_NO":no,"INVOICE_NO":"9"+no,"INVOICE_DATE":date.today().isoformat(),"PAYMENT_TYPE":"3","TOTAL_INVOICE":"10"}))
    db.session.commit()
with app.test_client() as c3:
    c3.post("/login",data={"phone":"0791234567","password":"12345678"})
    r=c3.post("/filing/save",data={"act":"auto","files":"2","per":"2"}); assert r.status_code==302
    with app.app_context():
        from app.models import SupplierPage
        pg={p.agent_no:p.page for p in SupplierPage.query.all()}; print(pg)
        assert pg["12"]=="1/1" and pg["11"]=="1/2" and pg["13"]=="2/1"
    h=c3.get("/s/PCSettings?sec=fil").data.decode(); assert "ملف 2" in h
    r=c3.post("/filing/save",data={"act":"pages","text":"1\t/\t1\tأ مورد\n13, 2/2\nxx"}); assert r.status_code==302
    with app.app_context():
        pg={p.agent_no:p.page for p in SupplierPage.query.all()}; print(pg); assert pg["13"]=="2/2"
    assert c3.get("/s/PCFiling").status_code==200
print("FILING OK")
with app.app_context():
    from app.models import ItemRequest
    db.session.add(ItemRequest(user_id=1, branch="Pharmacity", medicine_no="900", name_text="x", qty=2)); db.session.commit()
    db.session.add(ItemRequest(user_id=1, branch="H2O", medicine_no="900", name_text="x", qty=5, mode="custom")); db.session.commit()
with app.test_client() as c4:
    c4.post("/login",data={"phone":"0791234567","password":"12345678"})
    h=c4.get("/s/PCOrders").data.decode(); assert "محمد · Pharmacity" in h and "محمد · H2O +5" in h, "req tag"; assert 'class="pg"' in h
print("REQ OK")
with app.test_client() as c5:
    c5.post("/login",data={"phone":"0791234567","password":"12345678"})
    for k in ("drug","other"):
        r=c5.get("/print/near-expiry?kind="+k); assert r.status_code==200, k
print("NE OK")
with app.test_client() as c6:
    c6.post("/login",data={"phone":"0791234567","password":"12345678"})
    assert c6.post("/supplier/terms",data={"agent_no":"*","days":"45","basis":"stmt","stmt_day":"5","order_day":"16"}).status_code==302
    assert c6.post("/supplier/terms",data={"agent_no":"11","days":"","basis":"","stmt_day":"","order_day":"1"}).status_code==302
    h=c6.get("/s/PCSettings?sec=wh").data.decode(); assert "الافتراضي" in h and "ب مورد" in h
    with app.app_context():
        from app import galaxy
        from datetime import date as D
        tm=galaxy.terms(); print(tm["*"], tm["11"])
        print(galaxy.order_target("99",tm,D(2026,12,9)), galaxy.order_target("99",tm,D(2026,12,16)), galaxy.order_target("11",tm,D(2026,12,9)))
        assert galaxy.order_target("99",tm,D(2026,12,9))==D(2026,12,23)
        print(galaxy.due_date("99","2026-12-09",tm), galaxy.due_date("99","2026-12-03",tm))
    assert c6.get("/s/PCOrders").status_code==200
    assert c6.get("/s/PCSuppliers?agent=11").status_code==200
print("TERMS OK")
with app.test_client() as c7:
    c7.post("/login",data={"phone":"0791234567","password":"12345678"})
    h=c7.get("/s/PCOrders").data.decode(); assert "poOpt" in h
    print(c7.get("/api/wh-search?q=ashwa").json)
    with app.app_context():
        from app.models import PriceRow, OrderLine
        pr=PriceRow.query.first(); print("row", pr and pr.id)
    if pr:
        r=c7.post("/orders/add",data={"no":"900","name":"X","row":str(pr.id),"qty":"2","bonus":"5+1","urgent":"1"}); print(r.status_code, r.headers.get("Location"))
        h=c7.get(r.headers["Location"]).data.decode(); assert "كمان" in h
        r=c7.post("/orders/add-many",data={"pick":["%d|900|3|X"%pr.id]}); assert r.status_code==302
    r=c7.post("/orders/add",data={"no":"900","name":"X","agent":"وكيل","qty":"1"}); assert r.status_code==302
    with app.app_context(): print([(l.wh,l.qty,l.bonus) for l in OrderLine.query.all()])
    assert c7.get("/s/PCOrders").status_code==200
print("OPT OK")
with app.test_client() as c8:
    c8.post("/login",data={"phone":"0791234567","password":"12345678"})
    with app.app_context():
        db.session.add(GalaxyRow(source_table="RETURN_DEBIT_VOUCHER_TIT",row_key="r1",data={"MED_AGENT_NO":"5","RETURN_FLAG":"0","RETURN_DATE":"2026-08-01","RETURN_VOU_NO":"77","TOTAL_VOUCHER":"12.5","COST_CENTER":"0"})); db.session.commit()
    r=c8.post("/supplier/note",data={"a":"5","kind":"ملاحظة","text":"المندوب تأخر","back":"PCSuppliers"}); assert "tab=notes" in r.headers["Location"]
    h=c8.get("/s/PCSuppliers?agent=5&tab=notes").data.decode(); assert "المندوب تأخر" in h
    h=c8.get("/s/PCSuppliers?agent=5&tab=returns").data.decode(); assert "12.50" in h and "C62828; font-weight: 700\">" in h, h[-2000:]
    assert c8.get("/s/PCSuppliers?agent=5&tab=short").status_code==200
print("SUPTABS OK")
from app.models import Cheque, HomeTask
with app.test_client() as c9:
    c9.post("/login",data={"phone":"0791234567","password":"12345678"})
    with app.app_context():
        ch=Cheque(number="200",agent_no="5",amount=80,due_date=date.today(),kind="مطبوع",status="صادر"); db.session.add(ch); db.session.commit(); cid=ch.id
    r=c9.post("/cheques/save",data={"id":cid,"mobile":"1","post":"ask","to":"2027-01-15"}); assert r.headers["Location"].startswith("https://wa.me/"), r.headers["Location"]
    h=c9.get("/s/AdminCheques").data.decode(); assert "بانتظار الشركة" in h
    c9.post("/cheques/save",data={"id":cid,"mobile":"1","post":"yes"})
    with app.app_context():
        ch=db.session.get(Cheque,cid); assert str(ch.due_date)=="2027-01-15" and ch.old_due==date.today() and ch.ask_date is None
    c9.post("/home/task",data={"kind":"تعديل شيك","a":"5","pre":"شيك #200: ","text":"المبلغ غلط","back":"AdminCheques"})
    c9.post("/home/task",data={"kind":"طباعة شيك","a":"5"})
    h=c9.get("/s/Main").data.decode(); assert "شيك #200: المبلغ غلط" in h and "بتستناك (" in h
    with app.app_context(): tid=HomeTask.query.first().id
    c9.post("/home/task",data={"done":tid}); assert "شيك #200: المبلغ غلط" not in c9.get("/s/Main").data.decode()
    assert "مراجعة الحساب" in c9.get("/s/AdminSupplier?a=11&tab=stmt").data.decode()
print("ADMINM OK")
from app.models import StaffRequest, Shift, StaffNote
with app.app_context():
    s_=db.session.get(User,sub); s_.set_password("subpass1"); db.session.get(User,uid).set_password("emppass1"); db.session.commit()
cs=app.test_client(); ok(cs.post("/login",data={"phone":"0790000002","password":"subpass1"}),"sublogin")
ce=app.test_client(); ok(ce.post("/login",data={"phone":"0790000001","password":"emppass1"}),"emplogin")
d1=ws+timedelta(9)
ok(ce.post("/staff/me",data={"act":"request","kind":"leave","day":d1.isoformat(),"back":"StaffShifts"}),"leave2")
with app.app_context():
    r_=StaffRequest.query.filter_by(day=d1,kind="leave").first(); assert r_.status=="offer" and r_.other_user==sub and r_.deadline.hour==15, (r_.status,r_.other_user)
    rid=r_.id
h=cs.get("/s/Staff").data.decode(); assert "بتغطي محله" in h
ok(cs.post("/staff/me",data={"act":"answer","req_id":rid,"ok":"1","back":"Staff"}),"accept")
with app.app_context():
    assert StaffRequest.query.get(rid).status=="approved"
    sh=Shift.query.filter_by(day=d1).all(); assert [(x.user_id,x.replaces) for x in sh]==[(sub,uid)], ([(x.user_id,x.replaces,x.slot) for x in sh], sub, uid, d1)
    assert StaffNote.query.filter_by(target_kind="admin").filter(StaffNote.text.like("إجازة:%")).count()==1
# sub unavailable that weekday -> nosub -> escalate
d2=ws+timedelta(10)
ok(cs.post("/staff/me",data={"act":"offdays","off":[str(d2.weekday())],"back":"StaffShifts"}),"off")
ok(ce.post("/staff/me",data={"act":"request","kind":"leave","day":d2.isoformat(),"back":"StaffShifts"}),"leave3")
with app.app_context():
    r_=StaffRequest.query.filter_by(day=d2,kind="leave").first(); assert r_.status=="nosub", r_.status; rid=r_.id
h=ce.get("/s/StaffShifts").data.decode(); assert "رفع للإدارة" in h
ok(ce.post("/staff/me",data={"act":"escalate","req_id":rid,"back":"StaffShifts"}),"esc")
with app.app_context(): assert StaffRequest.query.get(rid).status=="pending"
# timeout passes to next (none left -> nosub)
d3=ws+timedelta(11)
ok(cs.post("/staff/me",data={"act":"offdays","back":"StaffShifts"}),"off2")
ok(ce.post("/staff/me",data={"act":"request","kind":"leave","day":d3.isoformat(),"back":"StaffShifts"}),"leave4")
with app.app_context():
    from datetime import datetime as DT
    r_=StaffRequest.query.filter_by(day=d3,kind="leave").first(); r_.deadline=DT(2020,1,1); db.session.commit(); rid=r_.id
c.get("/s/PCStaff")
with app.app_context(): r_=StaffRequest.query.get(rid); assert r_.status=="nosub" and r_.tried==str(sub), (r_.status, r_.tried)
# swap
d4=ws+timedelta(12)
ok(ce.post("/staff/me",data={"act":"request","kind":"swap","day":d4.isoformat(),"other_user":sub,"back":"StaffShifts"}),"swap")
with app.app_context(): r_=StaffRequest.query.filter_by(day=d4,kind="swap").first(); assert r_.status=="offer"; rid=r_.id
assert "تبدّل معه" in cs.get("/s/StaffShifts").data.decode()
ok(cs.post("/staff/me",data={"act":"answer","req_id":rid,"ok":"1","back":"StaffShifts"}),"swapok")
with app.app_context(): assert Shift.query.filter_by(day=d4).first().user_id==sub
r=ce.post("/staff/me",data={"act":"answer","req_id":rid,"ok":"1","back":"StaffShifts"}); assert r.status_code==403
print("SUBS OK")
with app.test_client() as ci:
    ci.post("/login",data={"phone":"0791234567","password":"12345678"})
    ok(ci.post("/settings/ins",data={"comp":"7","match":"member"}),"insm")
    ok(ci.post("/settings/ins",data={"service":"6"}),"inss")
    h=ci.get("/s/PCSettings?sec=ins").data.decode(); assert 'value="member" selected' in h and "مدنت" in h
print("INSSET OK")
with app.test_client() as cz:
    cz.post("/login",data={"phone":"0791234567","password":"12345678"})
    ok(cz.get("/s/PCSettings?sec=chat"),"chatset")
    from app.models import Topic
    with app.app_context(): tid=Topic.query.first().id; tname=Topic.query.first().name
    ok(cz.post("/community/save",data={"act":"members","topic":tid,"m":[str(sub)]}),"mem")
    ok(cz.post("/staff/slot-times",data={"s0":"09:00","e0":"15:00","s1":"15:00","e1":"23:00","s2":"","e2":"","s3":"","e3":""}),"times")
    h=cz.get("/s/PCSettings?sec=hol").data.decode(); assert 'value="09:00"' in h
h=ce.get("/s/Community").data.decode(); assert tname not in h, "hidden topic visible"
h=cs.get("/s/Community").data.decode(); assert tname in h
print("GEN OK")
with app.test_client() as ca:
    ca.post("/login",data={"phone":"0791234567","password":"12345678"})
    from app.models import OrderLine, ItemRequest
    from app import orders as O
    from datetime import datetime as DT
    with app.app_context():
        r_=ItemRequest.query.filter_by(medicine_no="900").first(); r_.urgent=True; db.session.commit()
        OrderLine.query.delete(); db.session.commit()
    h=ok(ca.get("/s/Admin"),"admin").data.decode()
    assert "المستعجل" in h, "urgent list"
    assert "بدون مورد" in h
    ag="11"
    for t in ["short","stmt","notes","dmg","ret"]:
        h=ok(ca.get("/s/AdminSupplier?a=%s&tab=%s&focus=900"%(ag,t)),"sup"+t).data.decode(); assert "ب مورد" in h
    r=ca.post("/supplier/note",data={"a":ag,"kind":"ملاحظة","text":"ن١","back":"AdminSupplier"}); assert "AdminSupplier" in r.headers["Location"] and "tab=notes" in r.headers["Location"]
    r=ca.post("/home/task",data={"a":ag,"kind":"مراجعة الحساب","back":"AdminSupplier"}); assert "AdminSupplier" in r.headers["Location"], r.headers["Location"]
    # order via agent, then edit / del / cancel_all
    ok(ca.post("/orders/add",data={"no":"900","name":"X","agent":"وكيلأ","qty":"3","back":"sup","a":ag}),"oadd")
    ok(ca.post("/orders/add",data={"no":"901","name":"Y","agent":"وكيلأ","qty":"2"}),"oadd2")
    with app.app_context(): ls=OrderLine.query.filter_by(wh="وكيلأ").all(); ids=[l.id for l in ls]; assert len(ls)==2
    h=ok(ca.get("/s/AdminOrders"),"ao").data.decode(); assert "بانتظار التأكيد" in h and "وكيلأ" in h and "ao-ph" in h
    ok(ca.post("/orders/line",data={"act":"edit","id":ids[0],"qty":"7","bonus":"10+2","tab":"m"}),"edit")
    ok(ca.post("/orders/line",data={"act":"del","id":ids[1],"tab":"m"}),"del")
    with app.app_context(): l=OrderLine.query.get(ids[0]); assert l.qty==7 and l.bonus=="10+2"; assert OrderLine.query.get(ids[1]) is None
    # stale draft -> reminder on Main + Admin
    with app.app_context(): l=OrderLine.query.get(ids[0]); l.at=DT.utcnow()-timedelta(days=4); db.session.commit()
    assert "طلبية ما تأكدت" in ca.get("/s/Main").data.decode() or "ما تأكد" in ca.get("/s/Main").data.decode()
    assert "ما تأكدت من" in ca.get("/s/Admin").data.decode()
    # booked: item 900 need drops while drafted
    with app.app_context(): assert "900" in O.booked()
    # confirm (with phone) -> wa, then late -> red, then cancel line -> back to shortages
    r=ca.post("/orders/send",data={"wh":"وكيلأ","wa":"1","phone":"079 111 2222","tab":"m"}); assert r.headers["Location"].startswith("https://wa.me/962791112222"), r.headers["Location"]
    with app.app_context(): l=OrderLine.query.get(ids[0]); assert l.status=="sent"; l.sent_at=DT.utcnow()-timedelta(days=9); db.session.commit()
    h=ca.get("/s/AdminOrders").data.decode(); assert "بانتظار الوصول" in h and 'data-c="red"' in h and "متأخرة" in h
    assert "تأكدت" in ca.get("/s/Admin").data.decode()
    ok(ca.post("/orders/line",data={"act":"cancel","id":ids[0],"tab":"m"}),"cancel")
    with app.app_context(): assert OrderLine.query.get(ids[0]).status=="cancelled"; assert "900" not in O.booked()
    ok(ca.post("/orders/add",data={"no":"900","name":"X","agent":"وكيلب","qty":"1"}),"oadd3")
    r=ca.post("/orders/line",data={"act":"cancel_all","wh":"وكيلب","tab":"m"}); assert r.headers["Location"].endswith("AdminOrders")
    with app.app_context(): assert OrderLine.query.filter_by(wh="وكيلب").count()==0
print("REVIEW OK")
if True:
    cn=app.test_client(); ce=app.test_client()
    cn.post("/login",data={"phone":"0791234567","password":"12345678"})
    ce.post("/login",data={"phone":"0790000001","password":"emppass1"})
    ok(ce.post("/supplier/note",data={"a":"11","kind":"بونص","text":"البونص ناقص","back":"Staff"}),"snote")
    from app.models import SupplierNote
    with app.app_context(): nid=SupplierNote.query.filter_by(text="البونص ناقص").first().id
    _r=cn.get("/s/AdminSupplier?a=11&tab=notes"); h=_r.data.decode()
    assert "افتح جلسة" in h
    r=cn.post("/supplier/note/done",data={"id":nid,"title":"البونص الجديد"}); assert "Chat" in r.headers["Location"], r.headers["Location"]
    with app.app_context(): n=SupplierNote.query.get(nid); assert n.done and n.session_id
    h=cn.get(r.headers["Location"]).data.decode(); assert "ب مورد: البونص الجديد" in h and "البونص ناقص" in h
    assert "انفتحت جلسة" in cn.get("/s/AdminSupplier?a=11&tab=notes").data.decode()
    assert ce.post("/supplier/note/done",data={"id":nid}).status_code==403
    h=cn.get("/s/AdminSupplier?a=11&tab=dmg").data.decode(); assert "Exp (" in h
print("NOTES OK")
ch=app.test_client(); r=ch.post("/login",data={"phone":"0791234567","password":"12345678"},headers={"User-Agent":"Mozilla/5.0 (Linux; Android 14) Mobile Safari"})
assert r.headers["Location"].endswith("/home"); r=ch.get("/home",headers={"User-Agent":"x Mobile y"}); assert r.headers["Location"].endswith("/s/AdminHome"), r.headers["Location"]   # phone home with cards (18-12)
assert ch.get("/home",headers={"User-Agent":"Windows NT"}).headers["Location"].endswith("/s/Main")
ck=app.test_client(); ck.post("/login",data={"phone":"0790000001","password":"emppass1"}); assert ck.get("/home").headers["Location"].endswith("/s/Staff")
assert ch.get("/app").status_code==200
print("HOME OK")
with app.app_context():
    from app.routes.admin import _agent_bonus
    db.session.merge(GalaxyRow(source_table="AGENT_BONUS",row_key="hb",data={"MED_AGENT_NO":"86","MEDICINE_NO":"23183","BONUS":"1","BONUS_QTY":"1","BONUS_DATE":"2026-11-22"}))
    db.session.merge(GalaxyRow(source_table="PURCHASE_LINES",row_key="hp",data={"MED_AGENT_NO":"86","MEDICINE_NO":"23183","BONUS":"0","QTY_IMPORT":"1","INVOICE_DATE":"2026-12-02"}))
    db.session.merge(GalaxyRow(source_table="AGENT_BONUS",row_key="hb2",data={"MED_AGENT_NO":"86","MEDICINE_NO":"25106","BONUS":"1","BONUS_QTY":"12","BONUS_DATE":"2026-01-06"}))
    db.session.merge(GalaxyRow(source_table="PURCHASE_LINES",row_key="hp2",data={"MED_AGENT_NO":"86","MEDICINE_NO":"25106","BONUS":"0","QTY_IMPORT":"2","INVOICE_DATE":"2026-10-06"}))
    db.session.commit()
    ab=_agent_bonus().get("86",{}); assert "23183" not in ab and "25106" in ab, ab
print("BONUS OK")
# ---- 15/16-12: deals ℹ️, item search + pin, postpone, staff request with an item, WhatsApp texts
with app.app_context():
    for t,k,d in [("MEDICINE_AGENT","77",{"MED_AGENT_NO":"77","MED_AGENT_NAME":"مستودع تجربة"}),
                  ("MEDICINE_CARD","9001",{"MEDICINE_NO":"9001","TRADE_NAME":"PANADOL TEST 24 TAB","MED_AGENT_NO":"77"}),
                  ("PURCHASE_LINES","p1",{"MED_AGENT_NO":"77","INVOICE_NO":"5","INVOICE_DATE":"2026-11-02","MEDICINE_NO":"9001","QTY_IMPORT":"10","BONUS":"2","DISCOUNT":"0","PHARMACY_PRICE":"1.5","COST_CENTER":"0"}),
                  ("PURCHASE_LINES","p2",{"MED_AGENT_NO":"77","INVOICE_NO":"6","INVOICE_DATE":"2026-12-01","MEDICINE_NO":"9001","QTY_IMPORT":"5","BONUS":"0","DISCOUNT":"7.5","PHARMACY_PRICE":"1.5","COST_CENTER":"1"})]:
        db.session.merge(GalaxyRow(source_table=t,row_key=k,data=d))
    db.session.commit()
L=c.get("/items/search?q=panadol test").json; assert L and L[0]["no"]=="9001", L
h=c.get("/deals/9001").data.decode(); assert "10+2" in h and "7.5%" in h, h
ok(c.post("/orders/pin",data={"no":"9001","name":"PANADOL TEST 24 TAB","a":"77","back":"sup"}),"pin")
h=c.get("/s/AdminSupplier?a=77").data.decode(); assert 'id="it9001"' in h and "مضاف" in h
assert 'id="pi9001"' in c.get("/s/PCOrders?tab=short").data.decode()
ok(c.post("/cut",data={"no":"9001","name":"PANADOL TEST 24 TAB","a":"77","agent":"مستودع تجربة","act":"later","back":"sup"}),"later")
h=c.get("/s/AdminSupplier?a=77").data.decode(); assert 'id="it9001"' not in h and "⏳ لحد" in h
ok(c2.post("/staff/me",data={"act":"item","name":"PANADOL TEST 24 TAB","medicine_no":"9001","urgent":"1","back":"StaffRequest"}),"urgent")
with app.app_context():
    from app.models import CutItem
    assert db.session.get(CutItem,"9001") is None, "urgent request ends the postponement"
for n in ("StaffRequest","Staff"):     # regression 15-12: a request with an item crashed this screen
    ok(c2.get("/s/"+n), n)
ok(c.post("/orders/unpin",data={"no":"9001","back":"sup","a":"77"}),"unpin")
ok(c.post("/settings/msgs",data={"key":"returns","text":"مرتجع {المورد} رقم {الرقم}"}),"msg")
r=c.post("/returns/send",data={"agent":"مستودع تجربة","number":"55","phone":"0790000000"})
from urllib.parse import unquote
assert unquote(r.headers["Location"]).endswith("مرتجع مستودع تجربة رقم 55"), r.headers["Location"]
ok(c.post("/settings/msgs",data={"key":"returns","reset":"1"}),"msgreset")
print("DEALS/PIN/POSTPONE/MSGS OK")
# ---- every screen opens for admin and staff, in Arabic and English (no server error)
import json as _json
names=list(_json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),"..","app","screens_meta.json"))))
for who, cl in (("admin", c), ("staff", c2)):
    for lang in ("ar", "en"):
        for n in names:
            r=cl.get("/s/%s?lang=%s" % (n, lang))
            assert r.status_code in (200, 302, 403), (who, lang, n, r.status_code)
print("ALL SCREENS OK")
with app.app_context():
    from app import models as M
    u=User.query.filter_by(phone="0790000001").first(); u.role="admin"; db.session.commit()
    M.seed_if_empty()
    assert User.query.filter_by(phone="0791234567").first().active is False
cx=app.test_client(); r=cx.post("/login",data={"phone":"0791234567","password":"12345678"}); assert r.status_code==200 and "غير صحيحة" in r.data.decode()
assert c.get("/s/Main").status_code==302   # old session of the demo admin is logged out
cy=app.test_client(); r=cy.post("/login",data={"phone":"0790000001","password":"emppass1"}); assert r.status_code==302
print("DEMO OFF OK")
# speed + install as app (PWA)
cp=app.test_client(); r=cp.get("/sw.js"); assert r.status_code==200 and r.headers.get("Service-Worker-Allowed")=="/"
assert cp.get("/static/manifest.webmanifest").status_code==200 and 'rel="manifest"' in cp.get("/login").data.decode()
r=cy.get("/app",headers={"Accept-Encoding":"gzip"},follow_redirects=True); assert r.status_code==200 and r.headers.get("Content-Encoding")=="gzip", "gzip"
import gzip as _gz; assert "<html" in _gz.decompress(r.data).decode()[:500].lower()
assert "Accept-Encoding" in r.headers.get("Vary","") and '"start_url":"/"' in cp.get("/static/manifest.webmanifest").data.decode()
assert "Content-Encoding" not in cy.get("/app",headers={"Accept-Encoding":"gzip;q=0"},follow_redirects=True).headers
print("PWA+GZIP OK")
# employees: edit phone, delete (mohamad 16-12) — run as the remaining admin
with app.app_context():
    from app.models import User as _U
    adm=_U(name="مدير٢",phone="0790009999",role="admin",active=True); adm.set_password("admpass12"); db.session.add(adm)
    vic=_U(name="محذوف",phone="0790008888",role="staff",active=True); vic.set_password("vicpass12"); db.session.add(vic); db.session.commit(); vid=vic.id; aid=adm.id
cd=app.test_client(); assert cd.post("/login",data={"phone":"0790009999","password":"admpass12"}).status_code==302
cv=app.test_client(); assert cv.post("/login",data={"phone":"0790008888","password":"vicpass12"}).status_code==302
cd.post("/staff/employee",data={"id":vid,"phone":"0790007777"})
cd.post("/staff/employee",data={"id":vid,"phone":"0790009999"})           # taken: refused
with app.app_context(): assert db.session.get(_U,vid).phone=="0790007777"
h=cd.get("/s/PCSettings").data.decode(); assert "محذوف" in h and "🗑" in h
cd.post("/staff/employee",data={"id":vid,"delete":"1"})
cd.post("/staff/employee",data={"id":aid,"delete":"1"})                    # never yourself
h=cd.get("/s/PCSettings").data.decode(); assert "محذوف" not in h
assert cv.get("/s/Staff").status_code==302                                 # logged out
assert cd.post("/staff/employee",data={"name":"جديد","phone":"0790007777","branch":"H2O","role":"staff","kind":"أساسي","rate":"1"}).status_code==302
with app.app_context(): assert db.session.get(_U,aid).role=="admin" and _U.query.filter_by(phone="0790007777").first().name=="جديد"
print("EMP DELETE OK")
# regression 16-12: an N/A mark that ends by itself crashed orders/admin screens (CutItem has no id)
with app.app_context():
    from app.models import CutItem as _C
    db.session.add(_C(medicine_no="901", name="x", until=date.today()-timedelta(days=1))); db.session.commit()
assert cd.get("/s/PCOrders").status_code==200 and cd.get("/s/Admin").status_code==200
with app.app_context(): assert db.session.get(_C,"901") is None
print("CUT END OK")
assert app.test_client().post("/login",data={"phone":"٠٧٩٠٠٠٩٩٩٩","password":"admpass١٢"}).status_code==302   # Arabic digits
print("LOGIN DIGITS OK")
with app.app_context():
    from app import galaxy as _g; _an = _g.agents_list()[0]
ok(cd.post("/lists/wh",data={"name":"الحوت","agent":_an[1]}),"whag")
ok(cd.post("/lists/wh",data={"name":"الحوت","agent":"نص ناقص"}),"whag2")
with app.app_context():
    from app.models import Warehouse as _W; assert db.session.get(_W,"الحوت").agent_no == _an[0]
print("WH SUPPLIER SEARCH OK")
# fingerprint device (ZKTeco UA300 via admin PC sync): punches -> approved day
import app.routes.base as _rb, app.routes.sync as _rs
_rb.INGEST_TOKEN = _rs.INGEST_TOKEN = "t0k"
with app.app_context(): _emp = _U.query.filter_by(phone="0790007777").first().id
ok(cd.post("/staff/employee",data={"id":_emp,"fp_no":"17"}),"fpno")
assert 'name="fp_no" value="17"' in cd.get("/s/PCSettings").data.decode()
_d = date.today().isoformat(); _H={"X-Sync-Token":"t0k"}
r=app.test_client().post("/ingest/FP_LOG",json={"key":["USER_ID","TS"],"rows":[{"USER_ID":"17","TS":_d+" 08:02:11"},{"USER_ID":"17","TS":_d+" 14:05:40"},{"USER_ID":"99","TS":_d+" 09:00:00"}]},headers=_H); assert r.status_code==200, r.data
assert app.test_client().post("/ingest/FP_LOG/finish",json={"rows":3},headers=_H).status_code==200
with app.app_context():
    _e = TimeEntry.query.filter_by(user_id=_emp, day=date.today()).first()
    assert (_e.time_in, _e.time_out, _e.status) == ("08:02", "14:05", "approved"), (_e.time_in,_e.time_out,_e.status)
    from app.models import SyncLog as _SL; assert not _SL.query.filter_by(source_table="FP_LOG").count()   # every-minute run must not reset caches
assert app.test_client().post("/ingest/FP_USER",json={"key":["USER_ID"],"rows":[{"USER_ID":"44","NAME":"Rose"}]},headers=_H).status_code==200
assert '44 · Rose' in cd.get("/s/PCSettings").data.decode()                  # device people offered in the fp box
ok(cd.post("/staff/employee",data={"id":_emp,"fp_no":"44 · Rose"}),"fpno2")
with app.app_context(): assert db.session.get(_U,_emp).fp_no == "44"
# same employee on the Pharmacity device under another number; number 44 there is someone else
ok(cd.post("/staff/employee",data={"id":_emp,"fp_no2":"5 · Rose P"}),"fpno3")
_y=(date.today()-timedelta(days=1)).isoformat()
app.test_client().post("/ingest/FP_LOG",json={"key":["BRANCH","USER_ID","TS"],"rows":[{"BRANCH":"Pharmacity","USER_ID":"5","TS":_y+" 15:00:00"},{"BRANCH":"Pharmacity","USER_ID":"5","TS":_y+" 21:00:00"},{"BRANCH":"Pharmacity","USER_ID":"44","TS":_d+" 07:00:00"}]},headers=_H)
assert app.test_client().post("/ingest/FP_LOG/finish",json={"rows":3},headers=_H).status_code==200
with app.app_context():
    _e = TimeEntry.query.filter_by(user_id=_emp, day=date.today()-timedelta(days=1)).first(); assert (_e.time_in,_e.time_out)==("15:00","21:00")
    _e = TimeEntry.query.filter_by(user_id=_emp, day=date.today()).first(); assert _e.time_in=="08:02"   # Pharmacity 44 is not Rose
print("FINGERPRINT OK")
# review file upload (أكيد ✓ links, ربط قديم غلط "ما في" rejects, unknown rows skipped)
import io as _io
from openpyxl import Workbook as _WB
with app.app_context():
    from app.models import PriceList as _PL, PriceRow as _PR
    _p=_PL(wh="الحوت",filename="t.pdf",rows=1,by="t"); db.session.add(_p); db.session.flush()
    db.session.add(_PR(list_id=_p.id,wh="الحوت",code="H1",name="PANADOL EXTRA 24 TAB",price=1.9,unit=1.9)); db.session.commit()
_wb=_WB(); _a=_wb.active; _a.title="أكيد"
_a.append(["المستودع","الاسم عند المستودع","صنفنا","رقم المادة","قرار"]); _a.append(["الحوت","PANADOL EXTRA 24 TAB","x",901,"✓"]); _a.append(["الحوت","NOT IN LIST","x",5,"✓"])
_o=_wb.create_sheet("ربط قديم غلط"); _o.append(["المستودع","الاسم عند المستودع","مربوط هلأ بـ","ليش غلط","الأصح عنا","قرار"]); _o.append(["ترقوميا","BioGenesis ashwaganda","","","ما في عنا نفس الصنف بالضبط",None])
_b=_io.BytesIO(); _wb.save(_b)
r=cd.post("/match/import",data={"file":(_io.BytesIO(_b.getvalue()),"m.xlsx")},content_type="multipart/form-data",follow_redirects=True); assert r.status_code==200; assert "انربط 1" in r.data.decode()
with app.app_context():
    from app.models import MatchLink as _ML
    _l=_ML.query.filter_by(supplier="الحوت",raw_name="PANADOL EXTRA 24 TAB").first(); assert _l and _l.status=="linked" and _l.medicine_no=="901" and _l.code=="H1", _l
    assert _ML.query.filter_by(supplier="ترقوميا",raw_name="BioGenesis ashwaganda").first().status=="rejected"
    assert not _ML.query.filter_by(raw_name="NOT IN LIST").first()
# 18-12: warehouse item info on the phone + bonus by quantity; Sari "B. DISC%" is the bonus in percent
from app import pricelists as _pl
_sari = """    CODE                    ITEM                   EXP. DATE    BONUS    B. DISC% PRICE   TAX %
    245050  Azitam-200mg/5ml,    D/Susp.  15ml     01/06/2028    3 / 2      60 %     3.030  4 %
    245176  Azma-ban   10 Mg  28Tab                31/10/2028    NET                10.750  4 %
"""
_r = _pl.parse_text(_sari, "الساري", "الساري")[1]
assert (_r[0]["bonus"], _r[0]["disc"], _r[0]["tax"], _r[0]["exp"]) == ([(3, 2)], 0, 4, "2028-06"), _r[0]
assert _r[0]["line"].startswith("245050 Azitam") and _pl.unit_price(_r[0]) == 1.818
ok(cd.post("/lists/wh",data={"name":"الساري","show_sent":"1","show":["bonus","line"]}),"whshow")
with app.app_context(): assert db.session.get(_W,"الساري").show == "bonus,line"
assert "شو بيطلع بالموبايل (2)" in cd.get("/s/PCLists").data.decode()
_ln=_sari.splitlines()[1]; _c=lambda t:[_ln.index(t),_ln.index(t)+len(t)]
_r=_pl.parse_cuts(_sari,"الساري",{"code":_c("245050"),"name":[_ln.index("Azitam")+2,_ln.index("15ml")+2],"bonus":_c("3 / 2"),"price":_c("3.030"),"exp":_c("01/06/2028"),"tax":[_ln.index("4 %"),len(_ln)]})[0]
assert len(_r)==2 and (_r[0]["name"],_r[0]["bonus"],_r[0]["tax"],_r[1]["bonus"],_r[1]["price"])==("Azitam-200mg/5ml, D/Susp. 15ml",[(3,2)],4,[],10.75), _r
print("WH INFO OK")
# 18-12: per-table caches, only-changed sync, fingerprints from the 1st of the month
_ev.remove(db.session, "after_commit", _clear_gx)   # from here the real cache rules are tested
_calls=[]
def _t_cache():
    _calls.append(1); return len(_gx._rows("MEDICINE_AGENT"))
with app.app_context():
    _n0=_gx.cached(_t_cache); _gx.cached(_t_cache); assert len(_calls)==1
_tc=app.test_client()
_post=lambda t,j: _tc.post("/ingest/%s"%t,json=j,headers=_H)
assert _post("INSURANCE_FORMS",{"key":"SERIAL_NO","rows":[{"SERIAL_NO":"x1"}]}).status_code==200
assert _post("INSURANCE_FORMS/finish",{"rows":1}).status_code==200
with app.app_context(): _gx.cached(_t_cache); assert len(_calls)==1, "another table's sync must keep this result"
assert _post("MEDICINE_AGENT",{"key":"MED_AGENT_NO","rows":[{"MED_AGENT_NO":"D1","MED_AGENT_NAME_A":"دلتا","_h":"h1"},{"MED_AGENT_NO":"D2","_h":"h2"}]}).status_code==200
_r=_post("MEDICINE_AGENT/finish",{"mode":"delta","rows":2,"changed":2,"gone":[]}); assert _r.json["changed"]==2
with app.app_context():
    assert _gx.cached(_t_cache)==_n0+2 and len(_calls)==2
    assert db.session.get(GalaxyRow,("MEDICINE_AGENT","D1")).data=={"MED_AGENT_NO":"D1","MED_AGENT_NAME_A":"دلتا"}
_hs=_tc.get("/ingest/MEDICINE_AGENT/hashes",headers=_H); assert _hs.status_code==200
_hd=dict(l.split("\t") for l in _hs.data.decode().splitlines()); assert _hd["D1"]=="h1" and _hd["D2"]=="h2"
assert _tc.get("/ingest/MEDICINE_AGENT/hashes").status_code==401
_r=_post("MEDICINE_AGENT/finish",{"mode":"delta","rows":len(_hd),"changed":0,"gone":[]}); assert _r.json["changed"]==0
with app.app_context(): _gx.cached(_t_cache); assert len(_calls)==2, "a sync with no change keeps the caches"
_r=_post("MEDICINE_AGENT/finish",{"mode":"delta","rows":len(_hd)-1,"changed":0,"gone":"D2"}); assert _r.json["pruned"]==1
with app.app_context():
    assert not db.session.get(GalaxyRow,("MEDICINE_AGENT","D2")) and _gx.cached(_t_cache)==_n0+1 and len(_calls)==3
_post("MEDICINE_AGENT/finish",{"mode":"delta","rows":10,"changed":0,"gone":[]})
_r=_post("MEDICINE_AGENT/finish",{"mode":"delta","rows":2,"changed":0,"gone":["D1"]}); assert _r.json["pruned"]==0, "a short read deletes nothing"
with app.app_context():
    from app.models import Offer as _Of
    _gx.cached(_t_cache); assert len(_calls)==3
from app import staff as _st
import inspect as _insp
assert "replace(day=1)" in _insp.getsource(_st.apply_fingerprints)
print("SYNC DELTA OK")
# admin phone home (mohamad 18-12): cards, monthly cheques, bell, back buttons, no insurance tab
assert cd.get("/home",headers={"User-Agent":"Mozilla/5.0 (iPhone) Mobile"}).headers["Location"].endswith("/s/AdminHome")
assert cd.get("/home",headers={"User-Agent":"Mozilla/5.0 (Windows NT 10.0)"}).headers["Location"].endswith("/s/Main")
with app.app_context():
    from app.models import Cheque as _Ch, HomeTask as _HT
    from app import cheques as _chq
    _t=date.today(); _f=_t.replace(day=1); _nx=(_f+timedelta(days=32)).replace(day=1)
    db.session.add_all([_Ch(number="HM1",agent_no="77",amount=1000.5,due_date=_t+timedelta(days=1),status="صادر"),
                        _Ch(number="HM2",agent_no="77",amount=99,due_date=_t,status="مصروف"),
                        _Ch(number="HM3",agent_no="77",amount=10,due_date=_t-timedelta(days=40),status="صادر")])
    db.session.add(_HT(kind="مراجعة الحساب",agent_no="77",text="تجربة الرئيسية",by="t")); db.session.commit()
    _op=[c for c in _Ch.query.all() if c.status in _chq.OPEN]
    _ms=sum(c.amount for c in _op if _f<=_chq.bank_day(c.due_date)<_nx)
    _htid=_HT.query.filter_by(text="تجربة الرئيسية").first().id
h=cd.get("/s/AdminHome").data.decode()
for w in ("شيكات الشهر","التأمين","المجتمع","الموظفين","مهام الإدارة","الموردين","التنبيهات","تجربة الرئيسية","شيكات تاريخها فات وما انصرفت"):
    assert w in h, w
assert "{:,.2f}".format(_ms) in h, "the month's open cheques"
assert "name=AdminInsurance" not in h.split("التبويبات")[1] and "/s/AdminInsurance" in h, "insurance is a card, not a tab"
assert cd.post("/home/task",data={"done":_htid,"back":"AdminHome"}).headers["Location"].endswith("/s/AdminHome")
with app.app_context(): assert db.session.get(_HT,_htid).done
assert "تجربة الرئيسية" not in cd.get("/s/AdminHome").data.decode().split("ah-tasks")[2]
for n in ("AdminSupplier","AdminInsurance","AdminOrders","AdminNotes","AdminStatement","AdminReturns","AdminDamaged","Chat"):
    assert "return h2oBk()" in open(os.path.join(os.path.dirname(os.path.abspath(__file__)),"..","app","templates","screens",n+".html")).read(), n
assert 'value="دلتا"' in cd.get("/s/Admin?q=دلتا").data.decode()
assert "Alerts" in cd.get("/s/AdminHome?lang=en").data.decode()
print("ADMIN HOME OK")
# staff app (mohamad 18-12): 5 tabs, fingerprints from the 1st, account = pay + notes, Friday on-call
import io as _io, openpyxl as _ox
from datetime import datetime as _DTm
with app.app_context():
    from app.models import User as _Us, TimeEntry as _TE, OnCall as _OC
    _eu=_Us(name="موظف التبويبات",phone="0790006161",role="staff",kind="أساسي",branch="H2O",active=True); _eu.set_password("tabspass1")
    db.session.add(_eu); db.session.commit(); _f1=date.today().replace(day=1)
    db.session.add(_TE(user_id=_eu.id,day=_f1,time_in="07:13",time_out="13:43",status="approved")); db.session.commit()
ct=app.test_client(); ok(ct.post("/login",data={"phone":"0790006161","password":"tabspass1"}),"tabs login")
h=ct.get("/s/Staff").data.decode()
_nav=h.split('aria-label="التبويبات"')[1]
for n in ("/s/Staff\"","/s/StaffShifts","/s/StaffRequest","/s/Community","/s/StaffAccount"):
    assert n in _nav, n
assert "/s/StaffPay" not in _nav and "/s/StaffNotes" not in _nav, "pay and notes live under my account"
assert "ملاحظة عن مورد" in h and "<details" not in h.split("st-sn")[0][-400:] and "📝 ملاحظة" not in h, "home: two clear buttons, no repeated tiles"
h=ct.get("/s/StaffShifts").data.decode()
assert "بصمتي هالشهر" in h and "07:13" in h and _f1.strftime("%d/%m") in h, "fingerprints from the 1st of the month"
h=ct.get("/s/StaffAccount").data.decode()
for w in ("حسابي","سحب من الراتب","إلي وللشفت","تفاصيل الراتب"):
    assert w in h, w
assert ct.post("/staff/note",data={"target_kind":"admin","target":str(aid),"text":"من حسابي","back":"StaffAccount"}).headers["Location"].split("?")[0].endswith("/s/StaffAccount")
assert "My account" in ct.get("/s/StaffAccount?lang=en").data.decode(); ct.get("/s/Staff?lang=ar")
# Friday on-call sheet: headers found by their words, merged day cells, phone without its 0
_fr=date.today()+timedelta(days=(4-date.today().weekday())%7)
_wb=_ox.Workbook(); _ws=_wb.active
_ws.append(["جدول مناوبات الصيدليات"]); _ws.append(["المنطقة","اسم الصيدلية","التاريخ","رقم الهاتف"])
_ws.append(["الشميساني","صيدلية الاختبار",_DTm(_fr.year,_fr.month,_fr.day),791112233]); _ws.append(["عبدون","صيدلية الثانية",None,"06 5555555"])
_bf=_io.BytesIO(); _wb.save(_bf)
_r=ct.post("/staff/oncall",data={"file":(_io.BytesIO(_bf.getvalue()),"m.xlsx")},content_type="multipart/form-data"); assert _r.status_code==403
with app.app_context(): assert _OC.query.count()==0, "only admin uploads"
r=cd.post("/staff/oncall",data={"file":(_io.BytesIO(_bf.getvalue()),"m.xlsx")},content_type="multipart/form-data")
assert "sec=hol" in r.headers["Location"]
with app.app_context():
    assert _OC.query.count()==2 and {o.day for o in _OC.query.all()}=={_fr}
    assert _OC.query.filter_by(pharmacy="صيدلية الاختبار").first().phone=="0791112233"
cd.post("/staff/oncall",data={"file":(_io.BytesIO(_bf.getvalue()),"m.xlsx")},content_type="multipart/form-data")
with app.app_context(): assert _OC.query.count()==2, "the same days are replaced, not doubled"
_csv=("التاريخ,الصيدلية,هاتف\n%s,صيدلية بعدين,0799999999\n" % (_fr+timedelta(days=7)).strftime("%d/%m/%Y")).encode()
cd.post("/staff/oncall",data={"file":(_io.BytesIO(_csv),"m.csv")},content_type="multipart/form-data")
cd.post("/staff/oncall",data={"file":(_io.BytesIO(b"x,y\n1,2\n"),"bad.csv")},content_type="multipart/form-data")
with app.app_context(): assert _OC.query.count()==3
h=ct.get("/s/StaffShifts").data.decode()
for _w in ("مناوبات الجمعة","صيدلية الاختبار",'href="tel:0791112233"',"صيدلية بعدين"): assert _w in h, _w
assert "صيدلية الاختبار" in cd.get("/s/AdminStaff").data.decode()
assert "صيدلية الاختبار" in cd.get("/s/PCSettings?sec=hol").data.decode()
print("STAFF APP OK")
# PC shell (mohamad 18-12): 8 menus on top, every PC screen and settings section in a menu, tabs, bigger home cards
from app.routes.base import PC_MENUS, GROUPS
cd.get("/s/Main?lang=ar")
_urls = [u for _l, its in PC_MENUS for _t, u, _nw in its]
assert [l for l, _i in PC_MENUS] == ["الرئيسية","المشتريات","الموردين","المالية","التأمين","الموظفين","الدعاية","الإعدادات"]
for _n, _l in GROUPS[0][1]:
    assert any(u.split("?")[0] == "/s/" + _n for u in _urls), _n
for _k in ("emp","hol","tasks","ins","wh","notes","fil","chq","chat","msgs"):
    assert "/s/PCSettings?sec=" + _k in _urls, _k
assert "/print/near-expiry" in _urls and "/sync-status" in _urls
for _u in _urls:
    assert cd.get(_u).status_code in (200, 302), _u
h = cd.get("/s/PCCheques").data.decode()
for _w in ('id="pcm"','id="pct"',"المشتريات","المالية","التزامات شهرية",'href="/s/PCSettings?sec=msgs"',"h2o-tabs"): assert _w in h, _w
assert 'class="bar"' not in h
assert 'id="pcm"' not in cd.get("/s/AdminHome").data.decode()
assert 'id="pcm"' not in cd.get("/s/Community").data.decode()
h = cd.get("/s/Main").data.decode()
for _w in ("شيكات الشهر","المجتمع","الدعاية","مطلوب هالشهر",'id="pcm"'): assert _w in h, _w
h = cd.get("/s/Main?lang=en").data.decode()
for _w in ("Purchasing","Finance","This month's cheques"): assert _w in h, _w
cd.get("/s/Main?lang=ar")
print("PC SHELL OK")
print("ALL OK")
