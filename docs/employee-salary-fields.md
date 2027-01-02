# Employee: salary and bank details

Only **HR Manager** and **Admin** see and change Salary Mode, Salary Currency, CTC, Bank Name, Bank A/C No., IFSC, MICR and IBAN
of an Employee (`employee_salary_fields.py`). Everybody else opens the employee as before, without these fields.

- **How:** Frappe's field level. The patch `employee_salary_fields` puts the fields at level 1 (Property Setters) and adds one
  level 1 permission row for each of the two roles. Nothing else of the Employee permissions changes, and the access sheet is not
  involved. To give another role access: Role Permissions Manager › Employee › add a rule at Level 1.
- **Covers** the form, list, report view, export, the API and link fetch. A save by somebody without level 1 keeps the values.
- **Gaps of Frappe closed by `install`** (before_request): two of these fields asked side by side in a list request, filter / sort by
  them, and old values in the form's change history. `get_base_salary` of the mobile app answers only who may see the salary.
- Not affected, as they read the database: Salary Slip, payroll reports, and the Employee Salary Report, which has its own roles
  (HR Manager, Admin; Custom Role of the report).
- **The mobile app** sends an employee their own record, so they can still see their own salary there.
