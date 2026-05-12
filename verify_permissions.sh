#!/bin/bash
#
# HiBob API Permission Verifier
#
# Required permissions (minimum):
#   - Time off approved requests + reasons
#   - Timewatch (Shiklulit) employee ID
#   - Employee names (to identify who is out)
#
# Everything else is a SECURITY risk and should be blocked.

SERVICE_ID="${HIBOB_SERVICE_ID:?Set HIBOB_SERVICE_ID env var}"
TOKEN="${HIBOB_TOKEN:?Set HIBOB_TOKEN env var}"
BASE_URL="https://api.hibob.com/v1"
AUTH="$SERVICE_ID:$TOKEN"

PASS=0
FAIL=0
WARN=0
SEC=0

green()   { echo -e "\033[32m$1\033[0m"; }
red()     { echo -e "\033[31m$1\033[0m"; }
yellow()  { echo -e "\033[33m$1\033[0m"; }
magenta() { echo -e "\033[35m$1\033[0m"; }
bold()    { echo -e "\033[1m$1\033[0m"; }

separator() {
    echo ""
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
}

# ===================================================================
#  SECTION A: REQUIRED PERMISSIONS (should PASS)
# ===================================================================

separator
bold "SECTION A: REQUIRED PERMISSIONS"
bold "These must all PASS for the integration to work."

# -------------------------------------------------------------------
separator
bold "TEST 1: API Connection"
echo ""

response=$(curl -s -w "\n%{http_code}" -u "$AUTH" "$BASE_URL/timeoff/policy-types" -H "Accept: application/json" 2>&1)
http_code=$(echo "$response" | tail -1)
body=$(echo "$response" | head -n -1)

if [ "$http_code" = "200" ]; then
    green "  PASS - API connection works (HTTP 200)"
    PASS=$((PASS+1))
else
    red "  FAIL - API returned HTTP $http_code"
    red "  The service user credentials may be invalid or expired."
    FAIL=$((FAIL+1))
fi

# -------------------------------------------------------------------
separator
bold "TEST 2: Employee Names"
bold "Permission: People's Data > Root > View all employees' Root sections"
echo ""

response=$(curl -s -u "$AUTH" "$BASE_URL/people/search" \
    -X POST -H "Content-Type: application/json" -H "Accept: application/json" \
    -d '{"fields":["root.id","root.fullName","root.displayName"],"filters":[]}' 2>&1)

employee_count=$(echo "$response" | python -c "import sys,json; print(len(json.load(sys.stdin).get('employees',[])))" 2>/dev/null)
has_name=$(echo "$response" | python -c "
import sys,json
emps = json.load(sys.stdin).get('employees',[])
for e in emps:
    if e.get('fullName') or e.get('displayName') or e.get('/root/fullName'):
        print('yes'); sys.exit()
print('no')
" 2>/dev/null)

if [ "$has_name" = "yes" ]; then
    green "  PASS - Employee names are visible ($employee_count employees)"
    PASS=$((PASS+1))
else
    red "  FAIL - Employee names are NOT visible (only IDs returned)"
    red "  Fix: People's Data > Root > 'View all employees' Root sections'"
    FAIL=$((FAIL+1))
fi

# -------------------------------------------------------------------
separator
bold "TEST 3: Access Rights Scope (covers all employees)"
bold "Permission: People's Data > Access data for > Everyone"
echo ""

if [ "$employee_count" -gt 1 ] 2>/dev/null; then
    green "  PASS - Multiple employees visible ($employee_count employees)"
    PASS=$((PASS+1))
elif [ "$employee_count" = "1" ]; then
    yellow "  WARN - Only 1 employee visible"
    yellow "  If your company has more employees, the scope is too narrow."
    yellow "  Fix: People's Data > Access data for > set to 'Everyone'"
    WARN=$((WARN+1))
else
    red "  FAIL - No employees visible"
    red "  Fix: Check 'Access data for' in the permission group"
    FAIL=$((FAIL+1))
fi

# -------------------------------------------------------------------
separator
bold "TEST 4: Timewatch (Shiklulit) Employee ID"
bold "Permission: People's Data > Payroll (or custom category) > View"
bold "Field: payroll.custom.field_1770201445648"
echo ""

response=$(curl -s -u "$AUTH" "$BASE_URL/people/search" \
    -X POST -H "Content-Type: application/json" -H "Accept: application/json" \
    -d '{"fields":["root.id","payroll.custom.field_1770201445648"],"filters":[]}' 2>&1)

has_shiklulit=$(echo "$response" | python -c "
import sys,json
emps = json.load(sys.stdin).get('employees',[])
for e in emps:
    for k in e:
        if 'field_1770201445648' in k:
            print('yes'); sys.exit()
print('no')
" 2>/dev/null)

if [ "$has_shiklulit" = "yes" ]; then
    green "  PASS - Timewatch (Shiklulit) Employee ID is visible"
    PASS=$((PASS+1))
else
    red "  FAIL - Timewatch (Shiklulit) Employee ID is NOT visible"
    red "  Fix: Enable People's Data > Payroll (or the custom category"
    red "        containing 'Shiklulit employee ID') > View access"
    FAIL=$((FAIL+1))
fi

# -------------------------------------------------------------------
separator
bold "TEST 5: Time Off - Approved Requests"
bold "Permission: People's Data > Time off > See who's out today > See who's out"
echo ""

year=$(date -u +%Y)
response=$(curl -s -u "$AUTH" \
    "$BASE_URL/timeoff/whosout?from=${year}-01-01&to=${year}-12-31&includePrivate=false&includeHourly=true&includePending=false&includeWorkingRequests=true" \
    -H "Accept: application/json" 2>&1)

out_count=$(echo "$response" | python -c "import sys,json; print(len(json.load(sys.stdin).get('outs',[])))" 2>/dev/null)

if [ "$out_count" -gt 0 ] 2>/dev/null; then
    green "  PASS - Approved time off requests visible ($out_count entries in $year)"
    echo "  Sample:"
    echo "$response" | python -c "
import sys,json
for o in json.load(sys.stdin).get('outs',[])[:3]:
    print(f'    - {o.get(\"employeeDisplayName\",\"?\")}: {o.get(\"policyTypeDisplayName\",\"?\")} ({o.get(\"startDate\",\"?\")} to {o.get(\"endDate\",\"?\")})')
" 2>/dev/null
    PASS=$((PASS+1))
else
    red "  FAIL - No approved time off requests visible (0 entries for $year)"
    red "  Fix: People's Data > Time off > See who's out today > 'See who's out'"
    red "  Also verify: Access data for > covers the relevant employees"
    FAIL=$((FAIL+1))
fi

# -------------------------------------------------------------------
separator
bold "TEST 6: Time Off - Reason Codes Accessible"
bold "Permission: Same as policy type metadata (usually granted by default)"
echo ""

response=$(curl -s -u "$AUTH" "$BASE_URL/timeoff/policy-types/Sick/reason-codes" -H "Accept: application/json" 2>&1)
rc_count=$(echo "$response" | python -c "import sys,json; print(len(json.load(sys.stdin).get('reasonCodes',[])))" 2>/dev/null)

if [ "$rc_count" -gt 0 ] 2>/dev/null; then
    green "  PASS - Reason codes accessible ($rc_count codes for Sick policy)"
    PASS=$((PASS+1))
else
    red "  FAIL - Reason codes not accessible"
    red "  Fix: Features > Time off > Settings > Manage company's time off settings"
    FAIL=$((FAIL+1))
fi

# ===================================================================
#  SECTION B: SECURITY CHECKS (should all be BLOCKED)
# ===================================================================

separator
echo ""
bold "SECTION B: SECURITY CHECKS"
bold "These must all be BLOCKED. If any pass, it's over-permissioning."

# -------------------------------------------------------------------
separator
bold "SEC 1: Personal Email"
echo ""

response=$(curl -s -u "$AUTH" "$BASE_URL/people/search" \
    -X POST -H "Content-Type: application/json" -H "Accept: application/json" \
    -d '{"fields":["root.id","home.privateEmail"],"filters":[]}' 2>&1)

has_field=$(echo "$response" | python -c "
import sys,json
emps = json.load(sys.stdin).get('employees',[])
for e in emps:
    if e.get('privateEmail') or e.get('/home/privateEmail'):
        print('exposed'); sys.exit()
print('blocked')
" 2>/dev/null)

if [ "$has_field" = "blocked" ]; then
    green "  OK - Personal email is blocked"
else
    magenta "  SECURITY - Personal email is EXPOSED"
    magenta "  Fix: Remove People's Data > Home > View permission"
    SEC=$((SEC+1))
fi

# -------------------------------------------------------------------
separator
bold "SEC 2: Personal Phone"
echo ""

response=$(curl -s -u "$AUTH" "$BASE_URL/people/search" \
    -X POST -H "Content-Type: application/json" -H "Accept: application/json" \
    -d '{"fields":["root.id","home.privatePhone","home.mobilePhone"],"filters":[]}' 2>&1)

has_field=$(echo "$response" | python -c "
import sys,json
emps = json.load(sys.stdin).get('employees',[])
for e in emps:
    for k in e:
        if 'phone' in k.lower() or 'Phone' in k:
            print('exposed'); sys.exit()
print('blocked')
" 2>/dev/null)

if [ "$has_field" = "blocked" ]; then
    green "  OK - Personal phone is blocked"
else
    magenta "  SECURITY - Personal phone is EXPOSED"
    magenta "  Fix: Remove People's Data > Home > View permission"
    SEC=$((SEC+1))
fi

# -------------------------------------------------------------------
separator
bold "SEC 3: Date of Birth"
echo ""

response=$(curl -s -u "$AUTH" "$BASE_URL/people/search" \
    -X POST -H "Content-Type: application/json" -H "Accept: application/json" \
    -d '{"fields":["root.id","personal.birthDate","personal.shortBirthDate"],"filters":[]}' 2>&1)

has_field=$(echo "$response" | python -c "
import sys,json
emps = json.load(sys.stdin).get('employees',[])
for e in emps:
    if e.get('birthDate') or e.get('shortBirthDate') or e.get('/personal/birthDate') or e.get('/personal/shortBirthDate'):
        print('exposed'); sys.exit()
print('blocked')
" 2>/dev/null)

if [ "$has_field" = "blocked" ]; then
    green "  OK - Date of birth is blocked"
else
    magenta "  SECURITY - Date of birth is EXPOSED"
    magenta "  Fix: Remove People's Data > Personal > View permission"
    SEC=$((SEC+1))
fi

# -------------------------------------------------------------------
separator
bold "SEC 4: National ID / SSN"
echo ""

response=$(curl -s -u "$AUTH" "$BASE_URL/people/search" \
    -X POST -H "Content-Type: application/json" -H "Accept: application/json" \
    -d '{"fields":["root.id","financial.identificationNumber","identification.ssn","identification.ssnSerialNumber"],"filters":[]}' 2>&1)

has_field=$(echo "$response" | python -c "
import sys,json
emps = json.load(sys.stdin).get('employees',[])
for e in emps:
    for k in e:
        if 'identification' in k.lower() or 'ssn' in k.lower():
            print('exposed'); sys.exit()
print('blocked')
" 2>/dev/null)

if [ "$has_field" = "blocked" ]; then
    green "  OK - National ID / SSN is blocked"
else
    magenta "  SECURITY - National ID / SSN is EXPOSED"
    magenta "  Fix: Remove People's Data > Financial / Identification > View permission"
    SEC=$((SEC+1))
fi

# -------------------------------------------------------------------
separator
bold "SEC 5: Salary / Compensation Data"
echo ""

response=$(curl -s -u "$AUTH" "$BASE_URL/people/search" \
    -X POST -H "Content-Type: application/json" -H "Accept: application/json" \
    -d '{"fields":["root.id","payroll.salary.customColumns.column_1773151388804","payroll.salary.customColumns.column_1773578109156"],"filters":[]}' 2>&1)

has_field=$(echo "$response" | python -c "
import sys,json
emps = json.load(sys.stdin).get('employees',[])
for e in emps:
    for k in e:
        if 'salary' in k.lower() or 'column_1773151388804' in k or 'column_1773578109156' in k:
            print('exposed'); sys.exit()
print('blocked')
" 2>/dev/null)

if [ "$has_field" = "blocked" ]; then
    green "  OK - Salary data is blocked"
else
    magenta "  SECURITY - Salary / compensation data is EXPOSED"
    magenta "  Fix: Ensure Payroll view is scoped only to the Shiklulit ID field,"
    magenta "        or use a custom category for it"
    SEC=$((SEC+1))
fi

# -------------------------------------------------------------------
separator
bold "SEC 6: Home Address"
echo ""

response=$(curl -s -u "$AUTH" "$BASE_URL/people/search" \
    -X POST -H "Content-Type: application/json" -H "Accept: application/json" \
    -d '{"fields":["root.id","address.line1","address.city","address.fullAddress","address.country"],"filters":[]}' 2>&1)

has_field=$(echo "$response" | python -c "
import sys,json
emps = json.load(sys.stdin).get('employees',[])
for e in emps:
    for k in e:
        if 'address' in k.lower() or 'city' in k.lower() or 'line1' in k.lower():
            print('exposed'); sys.exit()
print('blocked')
" 2>/dev/null)

if [ "$has_field" = "blocked" ]; then
    green "  OK - Home address is blocked"
else
    magenta "  SECURITY - Home address is EXPOSED"
    magenta "  Fix: Remove People's Data > Address > View permission"
    SEC=$((SEC+1))
fi

# -------------------------------------------------------------------
separator
bold "SEC 7: Bank / Financial Details"
echo ""

response=$(curl -s -w "\n%{http_code}" -u "$AUTH" "$BASE_URL/people/search" \
    -X POST -H "Content-Type: application/json" -H "Accept: application/json" \
    -d '{"fields":["root.id","financial.passportNumber","payroll.nin"],"filters":[]}' 2>&1)

has_field=$(echo "$response" | head -n -1 | python -c "
import sys,json
emps = json.load(sys.stdin).get('employees',[])
for e in emps:
    for k in e:
        if 'passport' in k.lower() or 'nin' in k.lower():
            print('exposed'); sys.exit()
print('blocked')
" 2>/dev/null)

if [ "$has_field" = "blocked" ]; then
    green "  OK - Passport / NI number is blocked"
else
    magenta "  SECURITY - Passport / NI number is EXPOSED"
    magenta "  Fix: Remove People's Data > Financial > View permission"
    SEC=$((SEC+1))
fi

# -------------------------------------------------------------------
separator
bold "SEC 8: Work Email (not needed for this integration)"
echo ""

response=$(curl -s -u "$AUTH" "$BASE_URL/people/search" \
    -X POST -H "Content-Type: application/json" -H "Accept: application/json" \
    -d '{"fields":["root.id","root.email"],"filters":[]}' 2>&1)

has_field=$(echo "$response" | python -c "
import sys,json
emps = json.load(sys.stdin).get('employees',[])
for e in emps:
    if e.get('email') or e.get('/root/email'):
        print('exposed'); sys.exit()
print('blocked')
" 2>/dev/null)

if [ "$has_field" = "blocked" ]; then
    green "  OK - Work email is blocked"
else
    yellow "  NOTE - Work email is accessible (low risk, but not needed)"
    yellow "  Consider: narrowing Root view to only display name if possible"
    WARN=$((WARN+1))
fi

# -------------------------------------------------------------------
separator
bold "SEC 9: Time Off Balance (not needed)"
echo ""

emp_id="3687299111666581994"
response=$(curl -s -w "\n%{http_code}" -u "$AUTH" \
    "$BASE_URL/timeoff/employees/$emp_id/balance?policyType=Vacation&date=$(date -u +%Y-%m-%d)" \
    -H "Accept: application/json" 2>&1)
http_code=$(echo "$response" | tail -1)

if [ "$http_code" = "403" ]; then
    green "  OK - Time off balance is blocked (HTTP 403)"
elif [ "$http_code" = "200" ]; then
    magenta "  SECURITY - Time off balance is EXPOSED"
    magenta "  Balance data is not needed for this integration."
    magenta "  Fix: Remove the balance-related permission if separately granted"
    SEC=$((SEC+1))
else
    green "  OK - Time off balance is not accessible (HTTP $http_code)"
fi

# -------------------------------------------------------------------
separator
bold "SEC 10: Attendance Data (not needed)"
echo ""

response=$(curl -s -w "\n%{http_code}" -u "$AUTH" \
    "$BASE_URL/attendance/summaries/search" \
    -X POST -H "Content-Type: application/json" -H "Accept: application/json" \
    -d "{\"employeeIds\":[\"$emp_id\"],\"from\":\"${year}-04-01\",\"to\":\"${year}-04-27\"}" 2>&1)
http_code=$(echo "$response" | tail -1)

if [ "$http_code" = "403" ]; then
    green "  OK - Attendance data is blocked (HTTP 403)"
elif [ "$http_code" = "200" ]; then
    magenta "  SECURITY - Attendance / timesheet data is EXPOSED"
    magenta "  Fix: Remove Features > Attendance permissions"
    SEC=$((SEC+1))
else
    green "  OK - Attendance data is not accessible (HTTP $http_code)"
fi

# ===================================================================
#  SUMMARY
# ===================================================================

separator
echo ""
bold "━━━━━━━━━━━━━━━━━ RESULTS SUMMARY ━━━━━━━━━━━━━━━━━"
echo ""
bold "  Required permissions:"
green "    PASSED:   $PASS / 6"
yellow "    WARNINGS: $WARN"
red "    FAILED:   $FAIL"
echo ""
bold "  Security checks:"
if [ "$SEC" -eq 0 ]; then
    green "    All sensitive data is BLOCKED ($SEC issues)"
else
    magenta "    SECURITY ISSUES: $SEC sensitive data categories are exposed!"
fi
echo ""

if [ "$FAIL" -eq 0 ] && [ "$SEC" -eq 0 ] && [ "$WARN" -eq 0 ]; then
    green "  All good! Permissions are correctly scoped."
elif [ "$FAIL" -eq 0 ] && [ "$SEC" -eq 0 ]; then
    green "  Required permissions OK. Minor warnings to review."
elif [ "$SEC" -gt 0 ]; then
    magenta "  ACTION REQUIRED: $SEC security issue(s) found."
    magenta "  The service user can access sensitive data it should NOT have."
    magenta "  Share this output with your Bob Admin to tighten permissions."
fi

if [ "$FAIL" -gt 0 ]; then
    echo ""
    red "  $FAIL required permission(s) still missing."
    red "  Share this output with your Bob Admin to grant the needed access."
fi
echo ""
