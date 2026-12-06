"""分条讲评：匿名证条的发行、复领与独立核验。

本包只依赖 Python 标准库，不访问证题台数据库，也不读取原卷。
"""

SLIP_PREFIX = 'QHSLIP1'
MANIFEST_KIND = 'qinghe-commentary-manifest'
MANIFEST_VERSION = 1
SLIP_VERSION = 1

MIN_STEPS = 2
MAX_STEPS = 8
