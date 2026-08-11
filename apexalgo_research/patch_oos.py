"""Adds oos_sharpe to the survivors export so the dashboard's last column has data.
Run from the apexalgo_research folder:  python patch_oos.py
"""
p = 'apexresearch/discover.py'
s = open(p).read()
old = '"dsr": r["gate_results"]["deflated_sharpe"]["dsr"],'
new = ('"dsr": r["gate_results"]["deflated_sharpe"]["dsr"],\n'
       '            "oos_sharpe": r["gate_results"].get("consistency", {}).get("oos_sharpe"),\n'
       '            "max_dd_r": r["stats"].get("max_dd_r"),')
if '"oos_sharpe"' in s:
    print('already patched')
elif s.count(old) == 1:
    open(p, 'w').write(s.replace(old, new))
    print('discover.py patched: survivors now export oos_sharpe and max_dd_r')
else:
    print('MANUAL EDIT NEEDED: found', s.count(old), 'matches, expected 1')

import ast
ast.parse(open(p).read())
print('discover.py parses ok')
