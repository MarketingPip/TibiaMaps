# [8.5] Inquisition Quest Full

**8.5** · Other · 1 file(s) · 213.2 KB

| | |
|---|---|
| Thread | https://otland.net/threads/8-5-inquisition-quest-full.48616/ |
| Author | Pewo (https://otland.net/members/pewo.54952/) |
| Forum | Maps |
| Version | `8.5` |
| Started | 2009-09-02T19:58:24-0400 |
| Tags | 8.5, attached |
| Files | 1 (213.2 KB) |
| Bundled | no |

## Description

LUA: function onUse(cid, item, fromPosition, itemEx, toPosition)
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
end PHP: <action uniqueid="1300" script="inqchests.lua" />
    <action uniqueid="1301" script="inqchests.lua" />
    <action uniqueid="1302" script="inqchests.lua" />
    <action uniqueid="1303" script="inqchests.lua" />
    <action uniqueid="1304" script="inqchests.lua" />
    <action uniqueid="1305" script="inqchests.lua" />
    <action uniqueid="1306" script="inqchests.lua" />
    <action uniqueid="1307" script="inqchests.lua" />
    <action uniqueid="1308" script="inqchests.lua" /> Download: Attachments [8.5] Inquisition By Smirnoff.rar [8.5] Inquisition By Smirnoff.rar 213.2 KB
					
					· Views: 1,335
					· VirusTotal Last edited by a moderator: Sep 3, 2009

## Files

| File | Size | sha256 | Source |
|---|--:|---|---|
| [`[8.5]+Inquisition+By+Smirnoff.rar`](assets/[8.5]+Inquisition+By+Smirnoff.rar) | 213.2 KB | `182456b09375ff14…` | https://otland.net/attachments/8-5-inquisition-by-smirnoff-rar.2849/ |

## Verify

```bash
sha256sum -c assets.sha256
```
