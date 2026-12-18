"""WhatsApp message wording, editable in PC settings (mohamad 15-12).
Each text has fields in {braces} that the system fills in."""
from urllib.parse import quote
from . import db
from .models import Setting

# key: (title, default text, fields)
TEXTS = {
    "order": ("طلب طلبية من المندوب",
              "صيدلية H2O - طلبية {المورد}\n{الأصناف}\n\nالرجاء تسجيل هذه الطلبية في أسرع وقت",
              ["المورد", "الأصناف"]),
    "order_line": ("سطر كل صنف بالطلبية", "{الصنف} × {الكمية}{البونص}", ["الصنف", "الكمية", "البونص"]),
    "order_bonus": ("كلمة البونص بسطر الصنف (إذا في بونص)", " + {البونص} بونص", ["البونص"]),
    "returns": ("إرسال تفاصيل المرتجع للمندوب",
                "صيدلية H2O - مرتجع {المورد}\nرقم المرتجع: {الرقم}\nالتاريخ: {التاريخ}\nالفرع: {الفرع}\nالمبلغ: {المبلغ}\n\nالرجاء استلام المرتجع وإصدار المرتجع الرسمي",
                ["المورد", "الرقم", "التاريخ", "الفرع", "المبلغ"]),
    "postpone": ("طلب تأجيل شيك",
                 "صيدلية H2O - طلب تأجيل شيك\nرقم الشيك: {رقم الشيك}\nالمبلغ: {المبلغ}\nالاستحقاق: {الاستحقاق}\nبدنا نأجله لحد: {التاريخ الجديد}",
                 ["رقم الشيك", "المبلغ", "الاستحقاق", "التاريخ الجديد", "المورد"]),
    "invite": ("رابط تسجيل موظف جديد", "أهلاً {الاسم}، هاد رابط تسجيلك بنظام H2O: {الرابط}", ["الاسم", "الرابط"]),
    "reset": ("رابط كلمة سر جديدة لموظف", "أهلاً {الاسم}، هاد رابط تختار فيه كلمة سر جديدة لنظام H2O: {الرابط}", ["الاسم", "الرابط"]),
}


def raw(key):
    st = db.session.get(Setting, "msg:" + key)
    return st.value if st and st.value else TEXTS[key][1]


def text(key, **vals):
    """The saved wording with its {fields} filled in (unknown braces stay as typed)."""
    out = raw(key)
    for k, v in vals.items():
        out = out.replace("{%s}" % k.replace("_", " "), str(v))
    return out


def phone(p):
    p = "".join(c for c in (p or "") if c.isdigit())
    return ("962" + p[1:]) if p.startswith("0") else p


def link(ph, msg):
    return "https://wa.me/%s?text=%s" % (phone(ph), quote(msg))
