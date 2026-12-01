Incident Management lab setup script (trainer only)

1. Set environment variables (no passwords in files):
     Windows PowerShell:  $env:SN_INSTANCE="https://dev12345.service-now.com"; $env:SN_USER="admin"; $env:SN_PASS="<password>"
     Mac/Linux:           export SN_INSTANCE=https://dev12345.service-now.com SN_USER=admin SN_PASS='<password>'
2. Dry run:   python setup_im_labs.py --data-dir ./Lab_Data --dry-run
3. Create:    python setup_im_labs.py --data-dir ./Lab_Data
4. Remove practice tickets: python setup_im_labs.py --cleanup   (only deletes incidents with correlation_id IMLAB-*)

Creates groups, callers, CIs, the knowledge article and the pre-loaded tickets for: Day 1 Lab 2 (4 LAB2 tickets), Lab 3 (3 misrouted + P1 + disk), Lab 5 (5 repeats), Day 2 Lab 1 (MI1 to MI3). Safe to re-run (skips what exists). Writes ticket_numbers.csv.
Learner-created tickets (Day 1 Lab 1, Lab 5 task 1, Day 2 Lab 5, the production scenarios) are NOT pre-loaded on purpose.

NOT TESTED on a real ServiceNow instance (only on a local mock). Check on one instance first; the knowledge base title "IT", the Escalation and On-hold choice lists and resolved-state rules depend on the release.
