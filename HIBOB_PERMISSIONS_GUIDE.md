# HiBob API Permissions Setup Guide

## Goal

Enable the service user `SERVICE-35992` to read the following data via the API:

1. **Timewatch (Shiklulit) Employee ID** -- to map HiBob employees to Timewatch users
2. **Time off requests** -- who's out, when, and why (including reason codes)
3. **Basic employee identity** -- names, so the data is meaningful

---

## Current State

| What | Status | Problem |
|---|---|---|
| Policy type metadata (names, units, reason codes) | Working | -- |
| Employee search (returns only HiBob ID) | Partially working | No name, email, or custom fields visible |
| Timewatch ID (`payroll.custom.field_1770201445648`) | Blocked | Payroll/custom category not viewable |
| Who's out / Out today | Returns empty `[]` | Time off request visibility not granted |
| Request changes | Returns empty `[]` | Same as above |
| Individual request details | 403 Forbidden | Time off request read not granted |

---

## Step-by-Step Permission Setup

All changes are made in **Bob Admin > Settings > Permissions** on the permission group that `SERVICE-35992` belongs to.

### Step 1: Enable Employee Identity (People's Data)

This allows the API to return employee names and emails.

**Path**: People's Data tab > **Root** section

| Checkbox | Why |
|---|---|
| View all employees' Root sections | Grants access to first name, last name, full name, display name, email |

### Step 2: Enable Timewatch ID (People's Data)

The Timewatch ID is stored in field `payroll.custom.field_1770201445648` ("Shiklulit employee ID"), which belongs to a custom category under payroll.

**Path**: People's Data tab > **Payroll** section

| Checkbox | Why |
|---|---|
| View all employees' Payroll sections | Grants access to the Shiklulit employee ID and other payroll custom fields |

If the field is under a separate custom category in the UI, look for the category that contains "Shiklulit employee ID" or "Legal entity" / "Finance sub-department" and enable view access on that category instead.

### Step 3: Enable Time Off Request Visibility (People's Data)

This is the critical permission that makes `whosout`, `outtoday`, and `requests/changes` return actual data.

**Path**: People's Data tab > **Time off** section

| Checkbox | Why |
|---|---|
| See who's out today > **See who's out** | Required for all endpoints that fetch time off requests (`/whosout`, `/outtoday`) |
| See who's out today > **See who's out because of a private policy or policies with a custom name** | Required to see private policy requests (e.g. Sick leave when configured as private). Also requires `includePrivate=true` query param. |
| Requests > **Create, edit all fields, and cancel people's requests that haven't been approved yet** | Required to see **pending** (not yet approved) requests. Also requires `includePending=true` query param. |

### Step 4: Confirm Access Rights Scope

This controls **which employees** the service user can see data for.

**Path**: People's Data tab > **Access data for**

| Setting | Recommended Value |
|---|---|
| Access data for | **Everyone** (all employees) |

If set to "Select people by condition", ensure the condition is broad enough. The default condition `Lifecycle status equals Employed` covers all active employees, which is usually sufficient.

If you also need data for terminated employees, remove the Lifecycle status condition or change it to "Any".

### Step 5: Save

Click **Save** on the permission group. Permission changes should take effect immediately for API calls.

---

## Verification

After saving, run these commands to verify each permission works:

### Verify employee names are visible

```bash
curl -u "SERVICE-35992:hRjbR1Ewx1zaZxzB2HElxtMpyCASjmOCNEzxSDLq" \
  "https://api.hibob.com/v1/people/search" \
  -X POST -H "Content-Type: application/json" \
  -d '{"fields":["root.id","root.fullName","root.email"],"filters":[]}'
```

Expected: employees with `fullName` and `email` fields populated.

### Verify Timewatch ID is visible

```bash
curl -u "SERVICE-35992:hRjbR1Ewx1zaZxzB2HElxtMpyCASjmOCNEzxSDLq" \
  "https://api.hibob.com/v1/people/search" \
  -X POST -H "Content-Type: application/json" \
  -d '{"fields":["root.id","root.fullName","payroll.custom.field_1770201445648"],"filters":[]}'
```

Expected: employees with a `Shiklulit employee ID` value.

### Verify time off requests are visible

```bash
curl -u "SERVICE-35992:hRjbR1Ewx1zaZxzB2HElxtMpyCASjmOCNEzxSDLq" \
  "https://api.hibob.com/v1/timeoff/whosout?from=2026-04-01&to=2026-04-30&includePrivate=true&includeHourly=true&includePending=true"
```

Expected: `{"outs": [ ... ]}` with actual time off entries.

### Verify request changes work

```bash
curl -u "SERVICE-35992:hRjbR1Ewx1zaZxzB2HElxtMpyCASjmOCNEzxSDLq" \
  "https://api.hibob.com/v1/timeoff/requests/changes?since=2026-04-01T00:00:00Z&includePending=true"
```

Expected: `{"changes": [ ... ]}` with request change entries.

---

## Summary Checklist

- [ ] **People's Data > Root** -- View all employees' Root sections
- [ ] **People's Data > Payroll** (or the custom category containing Shiklulit employee ID) -- View access enabled
- [ ] **People's Data > Time off > See who's out today > See who's out** -- Enabled
- [ ] **People's Data > Time off > See who's out today > See who's out because of a private policy** -- Enabled
- [ ] **People's Data > Time off > Requests > Create, edit all fields, and cancel...** -- Enabled (for pending requests)
- [ ] **Access data for** -- Set to Everyone (or at minimum all employed staff)
- [ ] **Save** the permission group
