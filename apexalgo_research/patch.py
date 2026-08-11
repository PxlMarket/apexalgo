import ast

p = 'apexresearch/discover.py'
s = open(p).read()
old = '"max_dd", "avg_win", "avg_loss",'
new = '"max_dd", "max_dd_r", "dd_abs", "avg_win", "avg_loss",'
if new in s:
    print('discover.py already patched')
elif s.count(old) == 1:
    open(p, 'w').write(s.replace(old, new))
    print('discover.py patched')
else:
    print('MANUAL: found', s.count(old), 'matches, expected 1')

for f in ['apexresearch/metrics.py', 'apexresearch/funnel.py', 'apexresearch/discover.py']:
    try:
        ast.parse(open(f).read())
    except SyntaxError as e:
        print('SYNTAX ERROR', f, e)

m = open('apexresearch/metrics.py').read()
fn = open('apexresearch/funnel.py').read()
d = open('apexresearch/discover.py').read()
print('1 metrics computes max_dd_r :', '"max_dd_r"' in m)
print('2 gates field max_dd_r      :', 'max_dd_r: float' in fn)
print('3 gate 4 uses max_dd_r      :', 'max_dd_r' in fn.split('def gate_max_drawdown')[1][:200])
print('4 zero-stats fallback       :', '"max_dd_r": 999' in fn)
print('5 discover row exports it   :', '"max_dd_r"' in d)