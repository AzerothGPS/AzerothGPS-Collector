"""AzerothGPS Collector: sends the NPC data an AzerothGPS Collector gathered in game to azerothgps.com, by itself.

It reads only the collected part of AzerothGPS's saved file (AzerothGPS_Collected), never the game's other files.
In the game folder it writes only Interface\\AddOns\\AzerothGPS\\CollectorSeen.lua, when it last uploaded (seen.py).
Opt-in, off by default; a pause switch; every upload logged with its id and a delete link. Nothing about the player
is sent: no account or character names, an anonymous install id only.
"""

APP_NAME = "AzerothGPS Collector"
VERSION = "0.1.13"
