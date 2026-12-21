### SPDX-License-Identifier: GPL-2.0-or-later

"""Parsers"""

from . import dpll
from . import gnss
from . import ts2phc
from . import phc2sys
from . import pmc
from . import ptp4l
from . import ptp4l_cpu
from . import ptp4l_sync_rate
from . import ptp4l_announce_rate
from . import ptp4l_delay_req
from . import ptp4l_delay_resp

PARSERS = {
    cls.id_: cls for cls in (
        dpll.TimeErrorParser,
        dpll.SMA1TimeErrorParser,
        gnss.TimeErrorParser,
        ts2phc.TimeErrorParser,
        phc2sys.TimeErrorParser,
        pmc.ClockClassParser,
        ptp4l.TimeErrorParser,
        ptp4l_cpu.CpuUsageParser,
        ptp4l_sync_rate.SyncRateParser,
        ptp4l_announce_rate.AnnounceRateParser,
        ptp4l_delay_req.DelayReqParser,
        ptp4l_delay_resp.DelayRespParser,
    )
}
