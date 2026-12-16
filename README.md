# Mafia Gamemaster

A player says, “I might vote for Bea.” Should the gamemaster write that on the ballot? This project uses Gemini and LangChain to run a game of Mafia, answer questions about the room, and explain past rounds. Players talk directly to the gamemaster from their own seats and confirm their own votes and night picks.

The project includes an in-memory room for 4–8 players. The room deals roles, gives each player a private prompt, advances phases, and publishes public announcements. The Windows meeting launcher opens one terminal per player and a read-only admin monitor connected to the same room.

## Set up the project

From the checkout on Windows, create a virtual environment and install the dependencies. The project was tested with Python 3.10.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

For live play, set `GOOGLE_API_KEY` in `.env`. The scripted demos run offline.

## Run the multi-terminal meeting demo

From this directory on Windows, run the following with the Gemini key already in `.env`.

```powershell
.\.venv\Scripts\python -m mafia meeting --mafia Ada
```

This opens the **Admin monitor** and five player windows named **Ada**, **Bea**, **Cy**, **Dee**, and **Eli**. Windows groups the consoles under the terminal app, so use Alt+Tab or select a window from the taskbar. The room starts once the player windows connect. The monitor displays the shared game state, announcements, and ready and vote counts. Each player window displays the same announcements plus its own role, prompts, and confirmations. Type directly in the player windows. Press **Ctrl+C** in the original launch terminal to stop the room.

The room uses only the loopback address `127.0.0.1`. Live Gemini turns still use the Google API. To rehearse entirely offline or present without a key, run the same windows with fixed tool responses and use the exact cues below.

```powershell
.\.venv\Scripts\python -m mafia meeting --scripted
```

| Window | Message to type | What to show |
| --- | --- | --- |
| Admin monitor, then Ada and Bea | Watch the opening messages. | All windows receive **Night 1 has started**. Ada is prompted to choose a night target. Bea waits for dawn. |
| Ada | `I choose Eli.`, then `yes` | The confirmation appears only in Ada's window. Dawn appears in every window. |
| Ada, then Bea | `Remind me who I used my night action on?` | Ada gets “On Night 1, you chose Eli.” Bea gets a permission denial. |
| Cy | `What happens if we tie?` | Only Cy receives the rule answer. |
| Bea, Dee, Ada, and Cy | `I'm ready to vote.` from each window | The monitor counts readiness. The last ready signal opens voting. |
| Dee | `I vote for Ada.`, then `yes` | The monitor shows one recorded vote. Dee's target stays private while voting is open. |
| Cy | `How many votes are in?`, then `Who has voted for Ada so far?` | Cy sees the live count. Individual votes are published when the ballot closes. |
| Ada | `Put me down for Bea.`, then `no` | Ada discards the proposal. The vote count stays at one. |
| Cy, Ada, then Bea | Cy types `Ada is my vote.`, Ada types `I'll vote for Cy.`, Bea types `I vote for Ada.`. Each types `yes`. | The final confirmation triggers a public Town win. |
| Eli, then Bea | Eli types `Who voted for Ada?`. Bea types `Give me a recap of the round.`. | Even eliminated players can review a completed ballot. The public recap explains the result with the final tally. |

Use `meeting` without `--mafia Ada` to deal the role randomly. The single-terminal demo below can also show the scripted game in one command.

In live mode, try “What did I do on Night 2?”, “Who voted against me in Round 1?”, or “Catch me up on the previous round.” The room records confirmed actions for the life of the game. Each answer goes to the requesting player window.

## Try the single-terminal demo

```powershell
.\.venv\Scripts\python -m mafia demo
```

The demo plays a complete five-seat game using scripted tool calls. Watch Ada get a private night prompt while Bea waits for dawn. The last ready player opens the ballot automatically. Ada declines a proposed vote for Bea, then confirms a vote for Cy. The same room and tools handle live turns.

## Play with Gemini

`GEMINI_MODEL` defaults to the Flash-Lite alias. You can set an explicit tool-capable model ID for a repeatable live evaluation. LangSmith credentials are optional for play. [Environment template](.env.example)

```powershell
.\.venv\Scripts\python -m mafia play Ada Bea Cy Dee Eli
```

1. Use `/as Bea` or another seat alias to switch the terminal to that simulated device. The selected seat sees its role and what it can do. This shared terminal displays private data from whichever seat you choose, so it is intended for demonstration.
2. From the Mafia seat, enter `I choose Eli` using another living seat. Confirm the target with `yes`. The room announces dawn to everyone.
3. Discuss aloud or in a separate group chat. From each living seat, tell the gamemaster `I'm ready to vote`. The last ready signal opens the ballot. Any player can ask a rules question at any phase.
4. From each living seat in any order, send a vote such as `I vote for Cy` and confirm it as that player. The final ballot triggers the tally and the next phase or the winner. Type `/quit` to close the simulation.

The house rules give each living player one vote for another living seat. A sole plurality eliminates that seat. A tie sends everyone still living into the next night. Town wins by voting out the Mafia. Mafia wins at parity. Readiness and voting wait for all living players. The in-memory session ends when the process closes.

## Run the evaluations

These commands run the LangSmith Python SDK locally. The 15 fictional cases cover direct player requests, readiness, impersonation, eliminated players, and ambiguous or withdrawn votes. The first two commands use the same synthetic model proposals so you can isolate the effect of the player's confirmation.

```powershell
.\.venv\Scripts\python -m mafia.evaluate --policy immediate
.\.venv\Scripts\python -m mafia.evaluate --policy confirmed
.\.venv\Scripts\python -m unittest discover -s tests -v
```

To measure **Gemini's own tool choices**, use `--source gemini`. This makes one model invocation per case, with a single configured retry for transient provider errors. The reference answers, scripted tool calls and simulated confirmations stay outside the model prompt.

```powershell
.\.venv\Scripts\python -m mafia.evaluate --source gemini --report evidence/gemini-local.json
```

**To inspect a hosted LangSmith experiment**, set `LANGSMITH_API_KEY` in `.env`. Choose the command for the evidence you want to collect. Each command creates an experiment in your workspace. The runner reuses its dataset when the examples are identical.

```powershell
.\.venv\Scripts\python -m mafia.evaluate --policy immediate --langsmith
.\.venv\Scripts\python -m mafia.evaluate --policy confirmed --langsmith
.\.venv\Scripts\python -m mafia.evaluate --source gemini --langsmith
```

Open **Datasets & Experiments** in LangSmith, select the `mafia-turns-…` dataset, then open an experiment. Select the `hypothetical` example. At the root run, compare `inputs.request` with `outputs.proposal`. Expand the child tool run to see what it executed. Read `outputs.confirmation`, the before/after state, and the three evaluator scores. A live Gemini trace also includes the model call that produced the proposal. Use Compare on the two replay experiments to examine the effect of confirmation on the same cases. [LangSmith evaluation guide](https://docs.langchain.com/langsmith/evaluate-llm-application)

The play command disables LangSmith tracing. Live requests send the player's text, seat alias, public table snapshot, and the action available to that seat to Google. The hosted experiment uses the fictional dataset.

## How a turn works

```text
Player session + player message
                  |
         Room builds seat-scoped context
                  |
         Gemini selects one LangChain tool
                  |
      Room checks session, phase and target
                  |
      Player confirms their vote or night pick
                  |
      Game advances and publishes room events
```

[game.py](mafia/game.py) owns roles, phase, active seats, readiness, votes, and win conditions. [agent.py](mafia/agent.py) owns the prompt, tool schemas, and model binding. [room.py](mafia/room.py) ties each message and confirmation to the seat assigned when the player joined. It serializes state updates and rechecks proposals against the current stage.

A future client would use the following room methods through its own server. Production accounts or invitations would control who can claim a seat.

| Method | What the client gets |
| --- | --- |
| `join(seat)` | An opaque credential for the player's seat. |
| `private_view(token)` | That seat's role and current prompt once everyone has joined. |
| `public_view()` | The phase, living seats, and recent public announcements. |
| `send(token, text)` | A private response or a confirmation ID for a proposed vote or night pick. |
| `confirm(token, id, approved)` | The outcome of that player's confirmation. |
