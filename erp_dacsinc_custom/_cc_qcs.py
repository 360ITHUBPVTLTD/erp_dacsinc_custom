"""TEMP (remove after): inspect / fix the local 'Quotation Form new' Client Script —
remove the two client-side custom_lead_id clearings that wipe a duplicate-lead quotation's
lead id before save. Run:
  bench --site dacsinc.local execute erp_dacsinc_custom._cc_qcs.dump
  bench --site dacsinc.local execute erp_dacsinc_custom._cc_qcs.fix
"""

import frappe

NAME = "Quotation Form new"

REFRESH_OLD = '''        // 2. Auto-set custom_lead_id if quotation_to is Lead
        if (frm.doc.quotation_to === "Lead" && frm.doc.party_name) {
            if (!frm.doc.custom_lead_id) {
                frm.set_value("custom_lead_id", frm.doc.party_name);
            }
        } else if (frm.doc.quotation_to !== "Lead") {
            if (frm.doc.custom_lead_id) {
                frm.set_value("custom_lead_id", "");
            }
        }'''

REFRESH_NEW = '''        // 2. Auto-set custom_lead_id when quotation_to is Lead. Never CLEAR it here:
        //    the server (validate_quotation) is the single source of truth, and a
        //    duplicate-lead quotation is raised "to Customer" yet must keep its lead id.
        if (frm.doc.quotation_to === "Lead" && frm.doc.party_name && !frm.doc.custom_lead_id) {
            frm.set_value("custom_lead_id", frm.doc.party_name);
        }'''

QTO_OLD = '''        } else {
            frm.set_value("custom_lead_id", "");
            frm.set_value("custom_lead_owner", "");
        }
        update_executive_details(frm);
    },'''

QTO_NEW = '''        } else {
            // Do NOT clear custom_lead_id here: a duplicate-lead quotation is raised
            // "to Customer" yet must keep its lead id; the server (validate_quotation)
            // decides the final value on save.
            frm.set_value("custom_lead_owner", "");
        }
        update_executive_details(frm);
    },'''


def dump():
    if not frappe.db.exists("Client Script", NAME):
        print("NO LOCAL Client Script named", NAME)
        return
    s = frappe.db.get_value("Client Script", NAME, "script") or ""
    print("len", len(s),
          "| has REFRESH_OLD:", REFRESH_OLD in s,
          "| has QTO_OLD:", QTO_OLD in s,
          "| custom_lead_id clears:", s.count('set_value("custom_lead_id", "")'))


def fix():
    if not frappe.db.exists("Client Script", NAME):
        print("NO LOCAL Client Script named", NAME, "- nothing to fix")
        return
    doc = frappe.get_doc("Client Script", NAME)
    s = doc.script or ""
    changed = []
    if REFRESH_OLD in s:
        s = s.replace(REFRESH_OLD, REFRESH_NEW)
        changed.append("refresh")
    if QTO_OLD in s:
        s = s.replace(QTO_OLD, QTO_NEW)
        changed.append("quotation_to")
    if not changed:
        print("No target blocks found - local script differs; left untouched.")
        return
    doc.script = s
    doc.save(ignore_permissions=True)
    frappe.db.commit()
    print("FIXED local:", changed,
          "| custom_lead_id clears remaining:", s.count('set_value("custom_lead_id", "")'))
