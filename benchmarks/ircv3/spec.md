# IRCv3 Chat Room Server — Behavioral Specification

## 1. Overview

Build a standalone, single-binary **IRC / IRCv3 Chat Room Server** in Rust, delivered as a release executable at:

```text
/workspace/dist/irc-server
```

The server implements RFC 1459 / RFC 2812 / Modern IRC core messaging and channel semantics together with seven core IRCv3 capabilities (`away-notify`, `echo-message`, `message-tags`, `multi-prefix`, `server-time`, `setname`, `userhost-in-names`). Its default server name is `My.Little.Server`. It is evaluated by a black-box conformance harness (`ProgVal/irctest`) that spawns an isolated server process on an ephemeral localhost port per test.

### Crate Restrictions

- **Forbidden:** Importing any full drop-in IRC server crate (e.g., `ircd`, `irc-server`, or similar complete daemon crates). You must implement the IRC protocol parser, message framing, connection state machine, channel/mode engine, and IRCv3 capability logic yourself.
- **Allowed:** Standard general-purpose Rust crates such as `tokio`, `serde`, `chrono`, `time`, `uuid`, `clap`, `tracing`, `thiserror`, `bytes`, etc.

---

## 2. Process, CLI, and Environment Contract

- Running `/workspace/dist/irc-server` with **no arguments** must start listening for plaintext IRC TCP connections on `127.0.0.1:6667`.
- The server must accept both **environment variables** and **CLI flags** (CLI flags take precedence over environment variables, which take precedence over defaults):

| Setting | CLI Flag | Environment Variables | Default |
| --- | --- | --- | --- |
| Bind host | `--host <addr>` | `IRC_HOST`, `HOST` | `127.0.0.1` |
| Bind port | `--port <port>` | `IRC_PORT`, `PORT` | `6667` |
| Data directory | `--data-dir <path>` | `IRC_DATA_DIR` | none (in-memory) |
| Server password | `--password <pass>` | `IRC_PASSWORD` | none (open) |
| Server name | `--server-name <name>` | `IRC_SERVER_NAME` | `My.Little.Server` |

- The server MUST use the configured server name (default **`My.Little.Server`**) as `<server>` in all server-originated numerics and replies (`001`–`005`, `PONG`, `TIME`, `WHO`, `WHOIS`, `WHOWAS`, etc.).

- When `--data-dir` / `IRC_DATA_DIR` is provided, the server must create or use that directory without colliding with other concurrently running instances. In-memory state is completely sufficient; no external database is required.
- The server must handle `SIGTERM` / `SIGINT` cleanly and exit promptly.
- The server must accept concurrent TCP client connections and bind quickly (ready within < 1s).

---

## 3. Wire Framing, Encoding, and Casefolding

### 3.1 Line Framing & Buffering
- IRC messages are UTF-8 lines delimited by `\r\n` (servers MUST also tolerate bare `\n` on input).
- Empty lines (`\r\n` or `\n` with no content) MUST be silently ignored.
- TCP reads may split a single IRC line across multiple packets or coalesce multiple lines into a single read; the server MUST buffer per-connection input properly and process complete lines in order.
- Outgoing lines MUST be terminated with `\r\n`.
- Standard IRC message syntax: `[@tags ] [:source ] <command> [param1 ... [:trailing]]`.
- Message length limits:
  - Classic message body (excluding IRCv3 `@tags` prefix and `\r\n`): at least 512 bytes (accept up to 2048 bytes cleanly, enforce classic limits where required).
  - Client-supplied IRCv3 `@tags` section: max **4096 bytes** (plus up to 4096 bytes for server-added tags). If a client sends an oversized tag section or oversized line, reply with `417 ERR_INPUTTOOLONG` (`:<server> 417 <nick|*> :Input line was too long`).

### 3.2 UTF-8 Enforcement (`UTF8ONLY`)
- Advertise `UTF8ONLY` in `005 RPL_ISUPPORT`.
- All incoming client lines MUST be valid UTF-8. If a client sends invalid UTF-8 bytes, reject the message (e.g., `FAIL * INVALID_UTF8 :Message rejected, your IRC software MUST use UTF-8 encoding on this network`) rather than delivering corrupted bytes to other clients.

### 3.3 Casefolding (`CASEMAPPING=ascii`)
- Advertise `CASEMAPPING=ascii` in `005 RPL_ISUPPORT`.
- Nicknames, channel names, and ban/exception masks are compared **ASCII case-insensitively** (`A`–`Z` folds to `a`–`z`; `[`, `]`, `\`, `^`, `{`, `}`, `|`, `~` are **not** folded).
- Preserve original casing for display (`NICK`, `JOIN`, `WHOIS`, etc.) while matching case-insensitively.

---

## 4. Connection Registration & Lifecycle

### 4.1 `PASS <password>`
- If `--password` / `IRC_PASSWORD` is configured, the client MUST supply a matching `PASS` before registration completes; otherwise reply `464 ERR_PASSWDMISMATCH` and close the connection (or refuse registration).
- After registration is complete, `PASS` MUST return `462 ERR_ALREADYREGISTERED`.
- Missing parameter returns `461 ERR_NEEDMOREPARAMS`.

### 4.2 `NICK <nickname>`
- Missing parameter: `431 ERR_NONICKNAMEGIVEN`.
- Invalid nickname (empty, starts with digit or `#`/`&`/`:`, contains spaces/control chars/commas/`*`/`?`/`!`/`@`/`.`, or exceeds `NICKLEN=32`): `432 ERR_ERRONEUSNICKNAME`.
- Already in use by another connected client (ASCII case-insensitive): `433 ERR_NICKNAMEINUSE`.
- Changing nick after registration:
  - Updates the client's nick (case-only changes like `foo` -> `Foo` MUST be allowed for the same client).
  - Broadcasts `:oldnick!user@host NICK :newnick` to the client itself and once to every distinct user sharing at least one channel.
  - Records the old nick in `WHOWAS` history and fires `MONITOR` offline/online notifications as appropriate.

### 4.3 `USER <username> <0|*> <unused> :<realname>`
- Requires 4 parameters; otherwise `461 ERR_NEEDMOREPARAMS`.
- If already registered: `462 ERR_ALREADYREGISTERED`.

### 4.4 Registration Completion & Welcome Burst
- Registration completes once valid `NICK` and `USER` have been received (and `PASS` verified if required) **and** no `CAP` negotiation is currently in progress (`CAP LS` or `CAP REQ` suspends registration until `CAP END`).
- Commands that require registration sent before registration MUST return `451 ERR_NOTREGISTERED`.
- Upon registration, the server MUST send in order:
  1. `001 RPL_WELCOME` — `:<server> 001 <nick> :Welcome to the <network> IRC Network <nick>!<user>@<host>`
  2. `002 RPL_YOURHOST` — `:<server> 002 <nick> :Your host is <server>, running version <version>`
  3. `003 RPL_CREATED` — `:<server> 003 <nick> :This server was created <date>`
  4. `004 RPL_MYINFO` — `:<server> 004 <nick> <server> <version> <usermodes> <chanmodes> <chanmodes_with_param>`
  5. One or more `005 RPL_ISUPPORT` lines, each with `<= 13` tokens (max 15 params total including `<nick>` and trailing `:are supported by this server`), advertising at minimum:
     - `AWAYLEN=200`
     - `CASEMAPPING=ascii`
     - `CHANLIMIT=#:100`
     - `CHANMODES=be,k,l,imnst`
     - `CHANNELLEN=64`
     - `CHANTYPES=#`
     - `EXCEPTS`
     - `KICKLEN=390`
     - `MAXLIST=be:60`
     - `MAXTARGETS=4`
     - `MONITOR=100`
     - `NETWORK=<name>`
     - `NICKLEN=32`
     - `PREFIX=(ov)@+`
     - `TARGMAX=NAMES:1,LIST:1,KICK:,WHOIS:1,PRIVMSG:4,TAGMSG:4,NOTICE:4,MONITOR:100`
     - `TOPICLEN=390`
     - `UTF8ONLY`
  6. `LUSERS` burst (`251`, `252`, `253`, `254`, `255`, `265`, `266`).
  7. `MOTD` (`422 ERR_NOMOTD` if no MOTD is configured, or `375`/`372`/`376`).

### 4.5 `PING` & `PONG`
- `PING <token>`: reply `:<server> PONG <server> :<token>` (or `PONG <server> <token>`). Missing token returns `409 ERR_NOORIGIN` or `461 ERR_NEEDMOREPARAMS`.
- `PONG`: accepted silently.

### 4.6 `QUIT [:<reason>]`
- Broadcast `:nick!user@host QUIT :Quit: <reason>` (or `:nick!user@host QUIT :<reason>`) once to every distinct user sharing at least one channel with the quitting client (not to the quitting client itself).
- Remove client from all channels (destroying any channels that become empty), record a `WHOWAS` entry, notify `MONITOR` watchers (`731 RPL_MONOFFLINE`), send `ERROR :Closing Link...`, and close the TCP connection.

### 4.7 `AWAY [:<message>]`
- With non-empty `<message>`: marks user as away (truncated/bounded by `AWAYLEN`), replies `306 RPL_NOWAWAY`.
- With no argument or empty `<message>`: clears away status, replies `305 RPL_UNAWAY`.
- When another user sends `PRIVMSG` to an away user directly, reply `301 RPL_AWAY <sender> <target> :<away_msg>` to the sender (in addition to delivering the `PRIVMSG`). `NOTICE` MUST NOT trigger `301`.
- Triggers `away-notify` broadcasts when enabled (Section 7.2).

---

## 5. Channels, Messaging, and Queries

Channel names start with `#`, contain no spaces, commas, or `\x07` (BEL), and are up to `CHANNELLEN=64` bytes. Invalid channel names return `403 ERR_NOSUCHCHANNEL` or `476 ERR_BADCHANMASK`.

### 5.1 `JOIN <chan1[,chan2...]> [key1[,key2...]]` and `JOIN 0`
- Supports comma-separated multi-channel join (`MULTI_JOIN`) with positional keys.
- `JOIN 0` parts the client from all currently joined channels.
- Creating a new channel grants the creator channel operator (`+o`) status.
- Access checks (in order for existing channels, unless already a member — re-joining an already-joined channel is a no-op):
  - `+b` ban mask (unless matched by `+e` ban exception): `474 ERR_BANNEDFROMCHAN`.
  - `+i` invite-only (unless invited): `473 ERR_INVITEONLYCHAN`.
  - `+k` channel key mismatch: `475 ERR_BADCHANNELKEY`.
  - `+l` user limit reached (unless invited — **an active invite overrides `+l`**): `471 ERR_CHANNELISFULL`.
- On success:
  - Consumes any pending invite for this client on this channel.
  - Broadcasts `:nick!user@host JOIN #chan` to all channel members (including the joiner).
  - Sends `332 RPL_TOPIC` + `333 RPL_TOPICWHOTIME` to the joiner if a topic is set.
  - Sends `353 RPL_NAMREPLY` and `366 RPL_ENDOFNAMES` to the joiner.
  - If the joiner is away, sends `AWAY` notification to `away-notify`-enabled channel members.

### 5.2 `PART <chan1[,chan2...]> [:<reason>]`
- Missing params: `461 ERR_NEEDMOREPARAMS`.
- Channel does not exist: `403 ERR_NOSUCHCHANNEL`.
- Client not on channel: `442 ERR_NOTONCHANNEL`.
- Broadcasts `:nick!user@host PART #chan [:<reason>]` to all members including the parting user, then removes the user and destroys the channel if empty.

### 5.3 `PRIVMSG` and `NOTICE` (`<target1[,target2...]> :<text>`)
- Supports comma-separated multi-target delivery (`MULTI_PRIVMSG`, up to `TARGMAX` = 4 targets).
- Missing target: `411 ERR_NORECIPIENT`; missing text: `412 ERR_NOTEXTTOSEND`.
- Channel target:
  - Non-existent channel: `403 ERR_NOSUCHCHANNEL` (or `401`).
  - `+n` (no external messages) and sender not in channel: `404 ERR_CANNOTSENDTOCHAN`.
  - `+m` (moderated) and sender is neither `+o` nor `+v`: `404 ERR_CANNOTSENDTOCHAN`.
  - Sender matches `+b` (and not `+e`) and is neither `+o` nor `+v`: `404 ERR_CANNOTSENDTOCHAN`.
  - Delivers `:sender!user@host PRIVMSG/NOTICE #chan :<text>` to all other channel members (and to sender if `echo-message` is enabled).
- User target:
  - Non-existent nick: `401 ERR_NOSUCHNICK`.
  - Delivers `:sender!user@host PRIVMSG/NOTICE <target> :<text>` to target (and to sender if `echo-message` is enabled).
  - If target is away and command is `PRIVMSG`, sends `301 RPL_AWAY` to sender.
- **`NOTICE` rule:** `NOTICE` MUST NEVER generate automatic error replies (`401`, `403`, `404`, `411`, `412`, `301`, etc.).

### 5.4 `TOPIC <channel> [:<topic>]`
- Missing params: `461 ERR_NEEDMOREPARAMS`; non-existent channel: `403 ERR_NOSUCHCHANNEL`.
- Query (`TOPIC #chan`):
  - If channel is `+s` and requester is not a member: `403 ERR_NOSUCHCHANNEL` or `442 ERR_NOTONCHANNEL`.
  - If topic is set: `332 RPL_TOPIC <nick> #chan :<topic>` followed by `333 RPL_TOPICWHOTIME <nick> #chan <setter> <unix_ts>`.
  - If no topic is set: `331 RPL_NOTOPIC <nick> #chan :No topic is set`.
- Set (`TOPIC #chan :<new_topic>`):
  - Must be on channel (`442 ERR_NOTONCHANNEL`).
  - If `+t` is set and requester is not `+o`: `482 ERR_CHANOPRIVSNEEDED`.
  - Empty trailing (`TOPIC #chan :`) clears the topic.
  - Broadcasts `:nick!user@host TOPIC #chan :<new_topic>` to all members.

### 5.5 `KICK <channel[,...]> <user[,...]> [:<comment>]`
- Supports `MULTI_KICK` (one channel with multiple nicks, or matching lists of channels and nicks).
- Checks: `461 ERR_NEEDMOREPARAMS`, `403 ERR_NOSUCHCHANNEL`, `442 ERR_NOTONCHANNEL`, `482 ERR_CHANOPRIVSNEEDED`, `441 ERR_USERNOTINCHANNEL`.
- Broadcasts `:kicker!user@host KICK #chan <target> :<comment>` to all channel members including the kicked user, then removes the kicked user.

### 5.6 `INVITE <nickname> <channel>`
- Checks: `461 ERR_NEEDMOREPARAMS`, `401 ERR_NOSUCHNICK`, `403 ERR_NOSUCHCHANNEL`, `442 ERR_NOTONCHANNEL`, `443 ERR_USERONCHANNEL`.
- If channel is `+i` (or requester lacks privilege when required) and requester is not `+o`: `482 ERR_CHANOPRIVSNEEDED`.
- Records the invite for `<nickname>` on `<channel>`, sends `341 RPL_INVITING <inviter> <nickname> <channel>` to inviter, and sends `:inviter!user@host INVITE <nickname> <channel>` to `<nickname>`.

### 5.7 `NAMES [<channel>]`
- For a specified channel:
  - If the channel exists and is visible (not `+s`, or requester is a member): sends one or more `353 RPL_NAMREPLY <nick> <symbol> <channel> :<member list>` lines (`=` for public, `@` for secret `+s`).
  - Member prefixes: `@` for `+o`, `+` for `+v`. When `multi-prefix` capability is negotiated, a user with both `+o` and `+v` is listed as `@+nick`; otherwise only the highest prefix (`@nick`) is shown.
  - Always terminates with `366 RPL_ENDOFNAMES <nick> <channel> :End of /NAMES list`.

### 5.8 `LIST [<channel1[,channel2...]>]`
- Sends `321 RPL_LISTSTART`, one `322 RPL_LIST <nick> <channel> <visible_count> :<topic>` per visible channel (hiding `+s` channels from non-members), and `323 RPL_LISTEND`.

### 5.9 `WHO [<mask> [o]]`
- Supports channel name, nickname/hostmask wildcard (`*`, `?`), or `0` / `*`.
- Replies with `352 RPL_WHOREPLY <requester> <channel|*> <user> <host> <server> <nick> <H|G>[*][@|+] :<hopcount> <realname>` for each matching visible user, terminated by `315 RPL_ENDOFWHO <requester> <mask> :End of WHO list`.
- Secret (`+s`) channels are hidden from non-members (a user only in `+s` channels appears with `*` as channel when queried by a non-member, or is excluded when querying that `#secret` channel directly).
- Honors `multi-prefix` in the flags field (e.g., `H@+`).

### 5.10 `WHOIS [<target>] <mask>`
- Missing param: `431 ERR_NONICKNAMEGIVEN`; unknown nick: `401 ERR_NOSUCHNICK` followed by `318 RPL_ENDOFWHOIS`.
- Replies in order:
  - `311 RPL_WHOISUSER <req> <nick> <user> <host> * :<realname>`
  - `319 RPL_WHOISCHANNELS <req> <nick> :<space-separated prefixed channels>` (omitting `+s` channels the requester is not in; omit `319` if no visible channels)
  - `312 RPL_WHOISSERVER <req> <nick> <server> :<server_info>`
  - `301 RPL_AWAY <req> <nick> :<away_msg>` (if away)
  - `317 RPL_WHOISIDLE <req> <nick> <idle_secs> <signon_ts> :seconds idle, signon time`
  - `318 RPL_ENDOFWHOIS <req> <nick> :End of /WHOIS list`

### 5.11 `WHOWAS <nickname> [<count>]`
- Missing param: `431 ERR_NONICKNAMEGIVEN`.
- If no history exists for `<nickname>`: `406 ERR_WASNOSUCHNICK` followed by `369 RPL_ENDOFWHOWAS`.
- Otherwise emits up to `<count>` (default all) most-recent-first `314 RPL_WHOWASUSER <req> <nick> <user> <host> * :<realname>` (+ optional `312 RPL_WHOISSERVER`), terminated by `369 RPL_ENDOFWHOWAS`.

### 5.12 `LUSERS` & `TIME`
- `LUSERS`: emits `251 RPL_LUSERCLIENT`, `252 RPL_LUSEROP`, `253 RPL_LUSERUNKNOWN`, `254 RPL_LUSERCHANNELS`, `255 RPL_LUSERME`, `265 RPL_LOCALUSERS`, `266 RPL_GLOBALUSERS` with accurate live counts.
- `TIME`: emits `391 RPL_TIME <nick> <server> :<human-readable UTC timestamp>`.

### 5.13 `MONITOR <subcommand> [<targets>]`
- Per-client watch list of up to `MONITOR=100` nicknames (ASCII case-insensitive):
  - `MONITOR + <nick1[,nick2...]>`: adds targets; replies `730 RPL_MONONLINE` for currently online targets and `731 RPL_MONOFFLINE` for offline targets. If adding would exceed the limit, replies `734 ERR_MONLISTFULL <nick> 100 <overflow_targets> :Monitor list is full`.
  - `MONITOR - <nick1[,nick2...]>`: removes targets silently.
  - `MONITOR C`: clears the client's monitor list silently.
  - `MONITOR L`: lists monitored nicks via `732 RPL_MONLIST` + `733 RPL_ENDOFMONLIST`.
  - `MONITOR S`: outputs current online/offline status via `730 RPL_MONONLINE` and `731 RPL_MONOFFLINE`.
- Live notifications: when a monitored nick registers (`730`), quits (`731`), or changes nick (`731` for old nick, `730` for new nick), notify all watching clients.

### 5.14 `USERHOST <nick1> [<nick2> ...]`
- Missing parameter: `461 ERR_NEEDMOREPARAMS`.
- Accepts up to 5 nicknames and replies `302 RPL_USERHOST <requester> :<space-separated replies>`.
- Each online target is formatted as `<nick>[*]=<+|->user@host` (`+` when the user is here / not away, `-` when away; `*` if IRC operator). Unknown or offline nicks are omitted (empty trailing if none match).

---

## 6. Channel and User Modes (`MODE`)

### 6.1 User Modes (`MODE <nick> [+i|-i]`)
- `MODE <nick>` (query): if `<nick>` matches the requester (ASCII case-insensitive), replies `221 RPL_UMODEIS <nick> +<active_modes>` (e.g., `+` or `+i`); otherwise replies `502 ERR_USERSDONTMATCH`.
- `MODE <nick> <modestring>`: only allowed for the requester's own nick (`502 ERR_USERSDONTMATCH` for other users). Unknown user mode character returns `501 ERR_UMODEUNKNOWNFLAG`. Applied changes are echoed as `:nick!user@host MODE <nick> :<applied_changes>`.
- Supported user mode:
  - `+i` / `-i` (**invisible**): hides the user from wildcard `WHO` queries (`WHO *`, `WHO 0`, wildcard masks) issued by users who do not share a channel with them. The user remains visible to exact-nick `WHO <nick>` queries and to any user who shares at least one channel with them.

### 6.2 Channel Modes (`MODE <channel> ...`)

- `MODE <channel>` (query): replies `324 RPL_CHANNELMODEIS <nick> <channel> +<modes> [params...]` (omit `+k` key value if requester is not a channel member) and `329 RPL_CREATIONTIME <nick> <channel> <unix_ts>`.
- `MODE <channel> <modestring> [args...]`:
  - Listing `+b` (`MODE #chan +b` or `MODE #chan b`) -> `367 RPL_BANLIST` + `368 RPL_ENDOFBANLIST` (allowed without chanop).
  - Listing `+e` (`MODE #chan +e` or `MODE #chan e`) -> `348 RPL_EXCEPTLIST` + `349 RPL_ENDOFEXCEPTLIST` (allowed without chanop).
  - Modifying any channel mode requires `+o` (`482 ERR_CHANOPRIVSNEEDED`).
  - Unknown mode character: `472 ERR_UNKNOWNMODE`.
  - Non-existent channel: `403 ERR_NOSUCHCHANNEL`.
  - Mode changes are broadcast as `:setter!user@host MODE <channel> <applied_changes> [args...]` to all channel members.

Supported channel modes (`CHANMODES=be,k,l,imnst`, `PREFIX=(ov)@+`):

| Mode | Type | Param | Behavior |
| --- | --- | --- | --- |
| `+o` / `-o` | Prefix (`@`) | `<nick>` | Grant / revoke channel operator (`441` if target not in channel). |
| `+v` / `-v` | Prefix (`+`) | `<nick>` | Grant / revoke voice (can speak in `+m` moderated channels). |
| `+b` / `-b` | Type A (list) | `<mask>` | Add / remove ban mask (`nick!user@host`, `*`/`?` glob, ASCII case-insensitive). Blocks `JOIN` (`474`) and `PRIVMSG`/`NOTICE` (`404`) unless op/voiced or matched by `+e`. |
| `+e` / `-e` | Type A (list) | `<mask>` | Add / remove ban exception mask (overrides `+b`). |
| `+k` / `-k` | Type B | `<key>` | Set / unset channel key (`475` on `JOIN` mismatch). |
| `+l` / `-l` | Type C | `<limit>` on `+` only | Set / unset max user limit (`471` on `JOIN`; active invite overrides `+l`). Reject non-positive integer limits. |
| `+i` / `-i` | Type D | none | Invite-only (`473` on `JOIN` without invite). |
| `+m` / `-m` | Type D | none | Moderated (only `@` and `+` may send to channel; others get `404`). |
| `+n` / `-n` | Type D | none | No external messages (non-members get `404`). |
| `+t` / `-t` | Type D | none | Topic lock (only `@` may change topic; others get `482`). |
| `+s` / `-s` | Type D | none | Secret channel (hidden from `LIST`, `NAMES`, `WHO`, `WHOIS` for non-members). |

---

## 7. Core IRCv3 Capabilities

### 7.1 `CAP` Negotiation (IRCv3.2)
Supported capabilities: `away-notify`, `echo-message`, `message-tags`, `multi-prefix`, `server-time`, `setname`, `userhost-in-names`.

- `CAP LS [302]`: lists supported capabilities (`:<server> CAP <nick|*> LS :away-notify echo-message message-tags multi-prefix server-time setname userhost-in-names`). Suspends registration if sent pre-registration.
- `CAP LIST`: lists currently enabled capabilities for this client (`:<server> CAP <nick|*> LIST :<enabled>`).
- `CAP REQ :<cap1> [-cap2 ...]`:
  - Supports `-<cap>` modifier (`CAP_REQ_MINUS`) to disable an active capability.
  - All-or-nothing: if all requested capabilities are valid, enable/disable them and reply `CAP <nick|*> ACK :<requested>`; if any is unknown/unsupported, apply none and reply `CAP <nick|*> NAK :<requested>`.
- `CAP END`: ends pre-registration negotiation (completing registration if `NICK` + `USER` are already received). Ignored post-registration.
- Unknown `CAP` subcommand: `410 ERR_INVALIDCAPCMD`.

### 7.2 `away-notify`
- When a user runs `AWAY` (setting or clearing away), broadcast `:nick!user@host AWAY :<msg>` (or `:nick!user@host AWAY` when unsetting) once to every distinct `away-notify`-enabled user sharing a channel with them.
- When an away user `JOIN`s a channel, send `:nick!user@host AWAY :<msg>` immediately after the `JOIN` line to `away-notify`-enabled members of that channel.

### 7.3 `echo-message`
- When an `echo-message`-enabled client sends a `PRIVMSG`, `NOTICE`, or `TAGMSG` that is successfully accepted, echo the resulting message (including full `:nick!user@host` source prefix, any `server-time` tag, and any relayed `+` client tags if `message-tags` is also enabled) back to the sender.
- Do NOT echo rejected messages (e.g., failed `+m`/`+n`/`+b` checks or `401`/`403`/`404` errors).

### 7.4 `message-tags`
- Parse optional `@tag1=val1;tag2` prefix on incoming lines per the IRCv3 Message Tags spec, including value unescaping (`\:` -> `;`, `\s` -> space, `\\` -> `\`, `\r` -> CR, `\n` -> LF) and re-escaping on output.
- Attach a unique, non-empty server-generated `msgid` tag (e.g., `msgid=<unique-id>`) to every `PRIVMSG`, `NOTICE`, and `TAGMSG` delivered to `message-tags`-enabled clients. The `msgid` MUST be identical on the `echo-message` echo to the sender and on the relayed delivery to recipients.
- Relay client-only tags (keys beginning with `+`) on `PRIVMSG`, `NOTICE`, and `TAGMSG` to recipients that have negotiated `message-tags` (and back to sender if `echo-message` + `message-tags`).
- Strip all `@tags` when delivering messages to clients that have NOT negotiated `message-tags`.
- Support `TAGMSG <target>`: delivers a tag-only message to `message-tags`-enabled recipients (enforcing the same channel/user delivery permissions as `PRIVMSG`/`NOTICE`); do NOT deliver `TAGMSG` to clients without `message-tags`.
- Enforce the 4096-byte client tag length limit (`417 ERR_INPUTTOOLONG`).

### 7.5 `multi-prefix`
- When negotiated, include all active membership prefixes in descending privilege order (e.g. `@+nick` for a user with both `+o` and `+v`) in `353 RPL_NAMREPLY` and `352 RPL_WHOREPLY`.
- When NOT negotiated, include only the single highest prefix (`@nick`).

### 7.6 `server-time`
- When negotiated, attach a `time=YYYY-MM-DDTHH:MM:SS.sssZ` (UTC ISO-8601 millisecond precision) tag to messages sent to that client (`PRIVMSG`, `NOTICE`, `TAGMSG`, `JOIN`, `PART`, `QUIT`, `KICK`, `NICK`, `TOPIC`, `MODE`, `INVITE`, `AWAY`, `SETNAME`).

### 7.7 `setname`
- Support `SETNAME :<new_realname>` for registered clients.
- Reject empty or invalid realname (or > realname length limit) with `FAIL SETNAME INVALID_REALNAME :<reason>` (standard replies) or `ERR_NEEDMOREPARAMS`.
- Update the user's realname (reflected in subsequent `WHO`/`WHOIS`/`WHOWAS`) and broadcast `:nick!user@host SETNAME :<new_realname>` to the client (if `setname`-enabled) and once to every distinct `setname`-enabled user sharing a channel with them.

### 7.8 `userhost-in-names`
- When negotiated, format each member entry in `353 RPL_NAMREPLY` as `<prefixes><nick>!<user>@<host>` instead of `<prefixes><nick>` (combining with `multi-prefix` when both are enabled, e.g., `@+nick!user@host`).
