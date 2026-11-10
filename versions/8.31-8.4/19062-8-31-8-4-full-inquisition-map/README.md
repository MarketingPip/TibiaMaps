# [8.31 - 8.4] FULL inquisition map

**8.31 - 8.4** · Maps · 2 file(s) · 250.2 KB

| | |
|---|---|
| Thread | https://otland.net/threads/8-31-8-4-full-inquisition-map.19062/ |
| Author | Lolzor (https://otland.net/members/lolzor.2111/) |
| Forum | Maps |
| Version | `8.31 - 8.4` |
| Started | 2009-01-04T18:30:22-0500 |
| Tags | 8.31, 8.4, attached |
| Files | 2 (250.2 KB) |
| Bundled | no |

## Description

Well here you have the full inquisition map with monster spawns and all the bosses. and here's the quest scripts: LUA: function onUse(cid, item, fromPosition, itemEx, toPosition)
       if item.uid == 1300 then
        queststatus = getPlayerStorageValue(cid,6076)
           if queststatus == -1 then
               doPlayerSendTextMessage(cid,MESSAGE_INFO_DESCR, "You have found robe of the underworld.")
               doPlayerAddItem(cid,8890,1)
               setPlayerStorageValue(cid,6076,1)
           else
               doPlayerSendTextMessage(cid,MESSAGE_INFO_DESCR, "It is empty.")
           end
       elseif item.uid == 1301 then
        queststatus = getPlayerStorageValue(cid,6076)
           if queststatus == -1 then
               doPlayerSendTextMessage(cid,MESSAGE_INFO_DESCR, "You have found a  Spellbook of Dark Mysteries.")
               doPlayerAddItem(cid,8918,1)
               setPlayerStorageValue(cid,6076,1)
           else
               doPlayerSendTextMessage(cid,MESSAGE_INFO_DESCR, "It is empty.")
           end
       elseif item.uid == 1302 then
        queststatus = getPlayerStorageValue(cid,6076)
           if queststatus == -1 then
               doPlayerSendTextMessage(cid,MESSAGE_INFO_DESCR, "You have found a Fireborn Giant Armor.")
               doPlayerAddItem(cid,8881,1)
               setPlayerStorageValue(cid,6076,1)
           else
               doPlayerSendTextMessage(cid,MESSAGE_INFO_DESCR, "It is empty.")
        end
       elseif item.uid == 1303 then
        queststatus = getPlayerStorageValue(cid,6076)
           if queststatus == -1 then
               doPlayerSendTextMessage(cid,MESSAGE_INFO_DESCR, "You have found a Master Archer's Armor.")
               doPlayerAddItem(cid,8888,1)
               setPlayerStorageValue(cid,6076,1)
           else
               doPlayerSendTextMessage(cid,MESSAGE_INFO_DESCR, "It is empty.")
           end
      elseif item.uid == 1304 then
        queststatus = getPlayerStorageValue(cid,6076)
           if queststatus == -1 then
               doPlayerSendTextMessage(cid,MESSAGE_INFO_DESCR, "You have found a Royal Crossbow.")
               doPlayerAddItem(cid,8851,1)
               setPlayerStorageValue(cid,6076,1)
           else
               doPlayerSendTextMessage(cid,MESSAGE_INFO_DESCR, "It is empty.")
           end
    elseif item.uid == 1305 then
        queststatus = getPlayerStorageValue(cid,6076)
           if queststatus == -1 then
               doPlayerSendTextMessage(cid,MESSAGE_INFO_DESCR, "You have found a Hellforged Axe.")
               doPlayerAddItem(cid,8924,1)
               setPlayerStorageValue(cid,6076,1)
           else
               doPlayerSendTextMessage(cid,MESSAGE_INFO_DESCR, "It is empty.")
           end
    elseif item.uid == 1306 then
        queststatus = getPlayerStorageValue(cid,6076)
           if queststatus == -1 then
               doPlayerSendTextMessage(cid,MESSAGE_INFO_DESCR, "You have found a Obsidian Truncheon.")
               doPlayerAddItem(cid,8928,1)
               setPlayerStorageValue(cid,6076,1)
           else
               doPlayerSendTextMessage(cid,MESSAGE_INFO_DESCR, "It is empty.")
           end
    elseif item.uid == 1307 then
        queststatus = getPlayerStorageValue(cid,6076)
           if queststatus == -1 then
               doPlayerSendTextMessage(cid,MESSAGE_INFO_DESCR, "You have found a Emerald Sword.")
               doPlayerAddItem(cid,8930,1)
               setPlayerStorageValue(cid,6076,1)
           else
               doPlayerSendTextMessage(cid,MESSAGE_INFO_DESCR, "It is empty.")
           end
    elseif item.uid == 1308 then
        queststatus = getPlayerStorageValue(cid,6076)
           if queststatus == -1 then
               doPlayerSendTextMessage(cid,MESSAGE_INFO_DESCR, "You have found a Warsinger Bow.")
               doPlayerAddItem(cid,8854,1)
               setPlayerStorageValue(cid,6076,1)
           else
               doPlayerSendTextMessage(cid,MESSAGE_INFO_DESCR, "It is empty.")
           end
    end
       return 1
end XML: <action uniqueid="1300" script="inqchests.lua" />
<action uniqueid="1301" script="inqchests.lua" />
<action uniqueid="1302" script="inqchests.lua" />
<action uniqueid="1303" script="inqchests.lua" />
<action uniqueid="1304" script="inqchests.lua" />
<action uniqueid="1305" script="inqchests.lua" />
<action uniqueid="1306" script="inqchests.lua" />
<action uniqueid="1307" script="inqchests.lua" />
<action uniqueid="1308" script="inqchests.lua" /> Attachments inquisition.rar inquisition.rar 243.2 KB
					
					· Views: 2,868
					· VirusTotal inquisition bosses.rar inquisition bosses.rar 7 KB
					
					· Views: 1,469
					· VirusTotal Last edited: Jan 10, 2009

## Files

| File | Size | sha256 | Source |
|---|--:|---|---|
| [`inquisition.rar`](assets/inquisition.rar) | 243.2 KB | `edb4c29c82ce2ef0…` | https://otland.net/attachments/inquisition-rar.1653/ |
| [`inquisition+bosses.rar`](assets/inquisition+bosses.rar) | 7.0 KB | `28fae706d48dc885…` | https://otland.net/attachments/inquisition-bosses-rar.1674/ |

## Verify

```bash
sha256sum -c assets.sha256
```
