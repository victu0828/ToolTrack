"""匯入所有模組的資料表，讓跨模組的外鍵（issue_id、tool_id）能互相找到。"""

from .actions import models as action_models  # noqa: F401
from .core import models as core_models  # noqa: F401
from .events import models as event_models  # noqa: F401
from .issues import models as issue_models  # noqa: F401
from .probecards import models as probe_card_models  # noqa: F401
from .runs import models as run_models  # noqa: F401
from .sat import models as sat_models  # noqa: F401
