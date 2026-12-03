"""AzerothGPS Collector: sends the NPC data an AzerothGPS Collector gathered in game to azerothgps.com, by itself.

It only reads: the collected part of AzerothGPS's saved file (AzerothGPS_Collected), never the game's other files,
and it never writes into the game folder. Opt-in, off by default; a pause switch; every upload logged with its id and
a delete link. Nothing about the player is sent: no account or character names, an anonymous install id only.
"""

APP_NAME = "AzerothGPS Collector"
VERSION = "0.1.1"
