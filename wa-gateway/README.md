# chuang-wa-gateway

A self-hosted WhatsApp gateway that speaks **GREEN-API's REST shapes over [Baileys](https://github.com/WhiskeySockets/Baileys)**
(WhatsApp's multi-device protocol from Node, no browser), linked as one device of your own WhatsApp number. No third
party carries the messages and nothing is billed.

A host already on the kit's Python `wa_gateway` module swaps to it with **one setting and no code change**:

```
WA_GATEWAY_URL=http://127.0.0.1:8790
```

`wa_gateway.api_host()` reads that variable, so every `send_message`, `send_reaction`, `delete_message`,
`get_group_data`, `get_state_instance` and the rest go to the gateway on the same `/waInstance<id>/<method>/<token>`
paths, with the same bodies and answers.

## What it answers

| GREEN-API method | Baileys |
|---|---|
| sendMessage, sendFileByUrl | `sendMessage` (text, image or document by URL) |
| sendReaction, editMessage, deleteMessage | `sendMessage` with `react` / `edit` / `delete` and the message's key |
| getGroupData, addGroupParticipant, removeGroupParticipant | `groupMetadata`, `groupParticipantsUpdate` |
| getContactInfo | `onWhatsApp` and the contacts the socket has seen |
| getStateInstance | the socket's connection |

Any other method answers 501, polls, getSettings, getContacts, getChatHistory and the message journals among them:
a gateway for a transition carries only what its host still calls (SMADPickleBot #2874, whose jokes are now kept from
each post as it arrives, not from a history read). Incoming messages are posted to
`WA_GATEWAY_WEBHOOK_URL` in GREEN-API's webhook JSON: `incomingMessageReceived` (text, extended text, quoted reply,
reaction, image, video, document, audio, sticker, a delete for everyone as `deletedMessage`), `outgoingMessageReceived`
(this account's own post from another device), `outgoingAPIMessageReceived` (sent through the gateway),
`editedMessage` and `stateInstanceChanged`, with `Authorization: Bearer <WA_GATEWAY_WEBHOOK_TOKEN>`.

**What GREEN-API keeps and Baileys does not:** recent messages and contacts. The gateway keeps its own journal of the
last 8 days (`journal.json`) so a reaction, edit, delete or quoted reply can name a message by its id alone; a message
from before the gateway was linked is not there.

## Settings (all from the environment)

| | |
|---|---|
| `WA_GATEWAY_INSTANCE`, `WA_GATEWAY_TOKEN` | the instance id and token callers put in the path; any other is refused, 401 |
| `WA_GATEWAY_TOKEN_ALSO` | a second value taken beside it while the token is rotated (the new one first, then the old); unset, only `WA_GATEWAY_TOKEN` is taken |
| `WA_GATEWAY_PORT`, `WA_GATEWAY_BIND` | default 8790 on 127.0.0.1 |
| `WA_GATEWAY_DIR` | the device's keys, the journal and stored files; default `~/.wa-gateway`. **Whoever holds it can read and send as the account**: never in a repo, a log or a copy |
| `WA_GATEWAY_WEBHOOK_URL`, `WA_GATEWAY_WEBHOOK_TOKEN` | where incoming events go; none set, nothing is posted |
| `WA_GATEWAY_PAIR` | the account's number, digits: link by an 8-letter code written to `<dir>/link-code.txt` |
| `WA_GATEWAY_MEDIA_URL` | the gateway's own address for incoming files (`<it>/media/<id>`, the webhook's `downloadUrl`); none, no file is kept |

## Linking, once

Start it with `WA_GATEWAY_PAIR` set. On the phone: WhatsApp, Settings, Linked devices, Link a device, **Link with
phone number instead**, and type the code from `link-code.txt` within about two minutes. The device presents itself
as Chrome on macOS: WhatsApp refused link codes for a device name it did not know. Keep the process running after the
link: a connection closed seconds after linking never saves its keys, and the next start asks to link again.

The device's keys are one SQLite file, `session.db` in `WA_GATEWAY_DIR`, over Node's built-in SQLite (Node 24 or newer).
A gateway that kept them as a `session` folder moves them in at its first start, every record compared, and sets the
folder aside as `session.before-sqlite` once the link opens: delete it, its keys are out of date. To link again from
nothing, stop the gateway, move `session.db`, `session.db-wal` and `session.db-shm` aside, and start it with
`WA_GATEWAY_PAIR`.

## Running two senders at once

While the hosted GREEN-API instance is still linked to the same number, leave the gateway's webhook off: both would
post every incoming message to the host.

## Risks

Baileys is an unofficial client, against WhatsApp's terms, as every hosted gateway's linked device is. Its open
issues report bans for messaging people who never wrote first and a passkey step on new devices. Pin its version.
Install only the `baileys` package from WhiskeySockets: a malicious fork stole sessions in 2026.

## Tests

`npm test`: the shapes (`test/shapes.test.js`) and the HTTP side against a fake socket (`test/gateway.test.js`).
