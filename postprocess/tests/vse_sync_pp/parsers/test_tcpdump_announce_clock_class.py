### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.parsers.tcpdump_announce_clock_class"""

from unittest import TestCase
from decimal import Decimal

from vse_sync_pp.parsers.tcpdump_announce_clock_class import AnnounceClockClassParser

from .test_parser import ParserTestBuilder


class TestAnnounceClockClassParser(TestCase, metaclass=ParserTestBuilder):
    """Test cases for vse_sync_pp.parsers.tcpdump_announce_clock_class.AnnounceClockClassParser"""
    constructor = AnnounceClockClassParser
    id_ = 'tcpdump/announce-clock-class'
    elems = ('timestamp', 'clock_class', 'clockAccuracy', 'offsetScaledLogVariance')
    accept = (
        # A full `tcpdump -tt -vv` Announce decode, as captured live on a
        # jumphost wired to a T-BC downstream port (gm clock accuracy 33 =
        # 0x21, gm clock variance 20061 = 0x4e5d, normalized back to the
        # hexadecimal form pmc's output uses).
        (
            "1798473824.977064 PTPv2, v1 compat : no, msg type : announce msg, "
            "length : 64, domain : 24, reserved1 : 0, Flags [timescale], "
            "NS correction : 0, sub NS correction : 0, reserved2 : 0, "
            "clock identity : 0xb4e9b8fffe5ec86b, port id : 1, seq id : 30380, "
            "control : 0 (Sync), log message interval : 253, "
            "originTimeStamp : 0 seconds 0 nanoseconds, origin cur utc :37, "
            "rsvd : 0, gm priority_1 : 128, gm clock class : 6, "
            "gm clock accuracy : 33, gm clock variance : 20061, "
            "gm priority_2 : 128, gm clock id : 0xb47af1fffed948b7, "
            "steps removed : 1, time source : 0x20",
            (Decimal('1798473824.977064'), 6, '0x21', '0x4e5d'),
        ),
        # A T-BC that has lost its upstream reference and self-declared a
        # holdover class. Shorter than the full decode: the parser only
        # needs the message type and the three grandmaster fields.
        (
            "1798473825.014020 PTPv2, v1 compat : no, msg type : announce msg, "
            "length : 64, domain : 24, gm clock class : 135, "
            "gm clock accuracy : 51, gm clock variance : 65535",
            (Decimal('1798473825.014020'), 135, '0x33', '0xffff'),
        ),
    )
    reject = ()
    discard = (
        'foo bar baz',
        'tcpdump: verbose output suppressed, use -v[v]... for full protocol decode',
        'listening on eno2np1, link-type EN10MB (Ethernet), snapshot length 262144 bytes',
        '4 packets captured',
        # Non-Announce PTP messages share the capture's BPF-independent shape
        "1798473824.976857 PTPv2, v1 compat : no, msg type : sync msg, "
        "length : 44, domain : 24, gm clock class : 6, gm clock accuracy : 33, "
        "gm clock variance : 20061",
        "1798473824.977062 PTPv2, v1 compat : no, msg type : follow up msg, "
        "length : 44, domain : 24",
        # An Announce whose decode was truncated before the grandmaster fields
        "1798473824.977064 PTPv2, v1 compat : no, msg type : announce msg, "
        "length : 64, domain : 24",
    )
    file = (
        '\n'.join((
            "1798473824.977064 PTPv2, v1 compat : no, msg type : announce msg, "
            "length : 64, domain : 24, gm clock class : 6, "
            "gm clock accuracy : 33, gm clock variance : 20061",
            "1798473824.976857 PTPv2, v1 compat : no, msg type : sync msg, length : 44, domain : 24",
            "1798473825.014020 PTPv2, v1 compat : no, msg type : announce msg, "
            "length : 64, domain : 24, gm clock class : 135, "
            "gm clock accuracy : 51, gm clock variance : 65535",
        )),
        (
            (Decimal('1798473824.977064'), 6, '0x21', '0x4e5d'),
            (Decimal('1798473825.014020'), 135, '0x33', '0xffff'),
        ),
    )
