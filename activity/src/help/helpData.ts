// Help content for the activity. `game` items explain how to play the in-app
// games; `command` items document the bot's slash/prefix commands with example
// usage. Searchable + categorized by the Help screen.

export interface HelpItem {
  name: string;
  emoji?: string;
  usage?: string; // for bot commands — example invocation
  desc: string;
  tip?: string;
}
export interface HelpSection {
  title: string;
  kind: "game" | "command";
  items: HelpItem[];
}

export const HELP: HelpSection[] = [
  {
    title: "🎮 Activity Games — How to Play",
    kind: "game",
    items: [
      { name: "Coin Flip", emoji: "🪙", desc: "Pick Heads or Tails and bet. Win pays 2× (double or nothing).", tip: "Pure 50/50 — the house edge is 0, so it's the fairest game here." },
      { name: "Blackjack", emoji: "🂡", desc: "Get closer to 21 than the dealer without busting. Hit, Stand, or Double on your first two cards. A natural blackjack pays 3:2.", tip: "Dealer stands on all 17. Double when you're strong (9–11)." },
      { name: "Video Poker", emoji: "🃏", desc: "Dealt 5 cards — tap to HOLD, then Draw. Pays by poker rank (up to 250× royal). Three variants: Jacks or Better (pair of Jacks+ pays), Deuces Wild (2s wild, Four Deuces = 200×) and Bonus Poker (Four Aces 80×, four 2s-4s 40×). After any win you can gamble it on Double-or-Nothing: pick a card higher than the dealer's to double, or Collect to bank it. The full paytable for the chosen variant is shown on screen.", tip: "Always hold a paying pair or better. On Double-or-Nothing the dealer card sets the bar — a low dealer card is a good gamble, a high one isn't." },
      { name: "Texas Hold'em", emoji: "🃏", desc: "Real-time multiplayer poker. Buy in, get 2 hole cards, bet across the flop/turn/river. Best 5-card hand wins the pot.", tip: "Open a second tab to fill the table for testing." },
      { name: "Xtreme Hold'em", emoji: "♠️", desc: "Ultimate-Hold'em vs the house (Solo) or a shared Table. Ante+Blind, then Play 4× preflop / 2× on the flop / 1× on the river, or fold. Optional Trips side bet.", tip: "Playing 4× preflop with a strong hand maximizes value; the blind pays bonuses on a straight or better." },
      { name: "War", emoji: "⚔️", desc: "One card vs the dealer — higher rank wins even money. Ties push.", tip: "Fast and simple; nothing to strategize." },
      { name: "Baccarat", emoji: "🃏", desc: "Bet Player (2×), Banker (1.95× after commission), or Tie (9×). Closest to 9 wins; third cards drawn by standard rules.", tip: "Banker is the statistically best bet despite the 5% commission." },
      { name: "Roulette", emoji: "🎡", desc: "Spin the wheel. Bet Red/Black/Even/Odd/Low/High (2×), a Dozen (3×), or a single number Straight (36×).", tip: "Outside bets win often but pay little; straights are rare but huge." },
      { name: "Keno", emoji: "🎱", desc: "Pick up to 10 numbers (1–80). 20 are drawn; payouts scale with how many you match.", tip: "Fewer picks = more reliable small wins; 10-spot chases the 10,000× jackpot." },
      { name: "Plinko", emoji: "📍", desc: "Drop a ball through the pegs. The slot it lands in sets your multiplier — edges pay big, the centre loses. Pick your risk: Low (safer, max 3×), Medium (max 8×) or High (boom-or-bust, 22× edges).", tip: "High variance — the ball lands centre most often, so High risk lives and dies on rare edge hits." },
      { name: "Scratch Cards", emoji: "🎫", desc: "Buy a card in any of 8 tiers (Bronze → Platinum, plus Cosmic, Ruby Bingo, Emerald Quick-Rip), then scratch the foil off with your finger/mouse to reveal the symbols. Match 3 to win — higher tiers add wilds, paytable multipliers and all-match jackpots. Bingo cards pay per completed row/column/diagonal; Quick-Rip has 3 independent strips that can each win. The outcome is decided when you buy; scratching just reveals it.", tip: "Each tier has its own bet range and feel — Bronze is cheap thrills, Platinum chases massive jackpots. Hit 'Reveal All' if you don't feel like scratching the whole card." },
      { name: "Craps", emoji: "🎲", desc: "Single-roll dice on a real felt table — stack chips on as many spots as you like, then roll once and every bet resolves. Over/Under 7 pay 2×, Lucky 7 pays 5× (same as the !craps command), plus the Field (2× / 3× on 2 & 12), Any Craps 8×, Yo-11 16×, and Snake Eyes / Boxcars at 30×.", tip: "The line bets (over/under/7) carry a steep edge — the Field and Any Craps are friendlier. Tapping a spot again presses your bet; shift-click (or Shift+its key) takes that one back down, and C clears the whole layout." },
      { name: "Mines", emoji: "💣", desc: "Reveal safe tiles to grow your multiplier, then Cash Out before you hit a mine. One mine ends the round.", tip: "More mines = bigger multiplier per reveal but higher risk. Cash out early and often." },
      { name: "Slots", emoji: "🎰", desc: "Spin three reels. Three-of-a-kind pays by symbol (7️⃣ = 100×); two 🍒 pays 2×.", tip: "💎 and 7️⃣ are the rare big payouts." },
      { name: "High-Low", emoji: "🔼", desc: "A card is shown; guess if the next is Higher or Lower. Even money; ties push.", tip: "Bet Higher on a 2, Lower on an Ace." },
      { name: "Horse Race", emoji: "🏇", desc: "Bet on a horse; odds range 2×–15×. Favorites win more often, longshots pay more.", tip: "The wheel/track is just animation — the winner is decided fairly server-side." },
      { name: "Driving Sim", emoji: "🏎️", desc: "Race the Oval or Circuit track for the best lap time. WASD/arrows to drive; stay on the asphalt or you'll bog down.", tip: "Cut the apex of corners — off-track grass caps your speed." },
      { name: "Quests", emoji: "🗡️", desc: "A choose-your-own-adventure for Bucks + RPG XP. Some choices require a stat (locked if you don't meet it). 45-min cooldown.", tip: "Level up via the bot's !skilltree to unlock more quest paths." },
      { name: "Pets", emoji: "🐾", desc: "View your collection and battle a wild pet (PvE) for Bucks + pet XP. Type matchups matter.", tip: "Adopt and manage pets with the bot; battles here level them up." },
      { name: "Wordle", emoji: "📝", desc: "The daily 5-letter word puzzle — 6 tries. Type on your keyboard or the on-screen one; tiles flip green (right spot), yellow (wrong spot), or grey (not in the word). Solve fast for more Bucks: 1st guess 1,500, then 1,300 / 1,100 / 900 / 700, down to 600 on the 6th. One play per day, shared with the !wordle command.", tip: "Open with a vowel-rich word like ADIEU or AROSE, then use the grey/yellow clues to narrow it down." },
      { name: "Trivia", emoji: "❓", desc: "Answer multiple-choice questions for Bucks. Solo or at a shared multiplayer table — pick the right answer before the timer runs out. Faster correct answers and streaks pay more.", tip: "There's no penalty for a wrong guess on the clock — if you're unsure, lock in your best shot before time expires." },
      { name: "Wavelength", emoji: "🌈", desc: "Multiplayer party game (2+). Each round one player is the Psychic — they see a hidden 0–100 target on a spectrum dial and write a one-line clue (no numbers!). Everyone else dials in, can adjust until all are locked, then calls whether the truth is LEFT or RIGHT of their guess for a bonus. The 2|3|4|3|2 wedge scores points racing to 10 — the match winner banks a 500-Buck bonus on top of round Bucks (bullseye 200, hot 120, warm 60; Psychic 50/scorer). Team mode (lobby setting, 2+ per team) is the full board game: one shared dial per team, the opposing team's majority L/R call steals a point, bullseyes block the steal, and a trailing team that lands a 4 keeps the turn.", tip: "Aim your clue at the centre of the wedge — and don't sleep on the L/R call, it wins sudden-death matches." },
      { name: "Gin Rummy", emoji: "🍸", desc: "Classic gin — draw, discard, and meld sets/runs. Knock when your deadwood is ≤10 (gin = 0 deadwood, +25 bonus; undercut the knocker for +25). Play solo vs the House (stake pays 1:1, gin adds a half-stake bonus) or head-to-head where the winner takes the pot. Dead hand at 2 stock cards = stakes refunded.", tip: "Take the upcard only when it actually lowers your deadwood — telegraphing your melds is how you get undercut." },
      { name: "Cribbage", emoji: "📌", desc: "Head-to-head race to 121. Discard 2 to the crib, peg during the play (15s, pairs, runs, 31), then count hands + crib with the starter. Winner takes the pot; skunk your opponent (hold them under 91) for a house-funded half-stake bonus.", tip: "Don't gift the crib — never discard a 5 or touching cards to your opponent's crib." },
      { name: "Risk", emoji: "🗺️", desc: "Full-screen world conquest, 2–5 seats (add 🤖 AI generals for solo play). Reinforce, attack with dice, fortify — first to 25 territories dominates. Every seat antes into the pot (AI stakes matched by the house) and the winner takes ALL of it. Leaving mid-game forfeits your stake and an AI takes over your armies.", tip: "Hold Australia or South America early — small continents pay steady bonuses while the big ones bleed armies." },
      { name: "Liar's Dice", emoji: "🎲", desc: "Perudo for 2–8: everyone antes and rolls hidden dice; raise the table-wide bid or call LIAR. 1s are wild (except on aces bids); the loser of a call drops a die — last player holding dice takes the whole pot.", tip: "Count your own dice first: with 5 of the 20 dice in your hand, you only need a sixth of the rest to hit." },
      { name: "Battleship", emoji: "🚢", desc: "1v1 stake duel: place your 5 ships, alternate shots, sink all five to take the 2×-stake pot. Auto-place if you're lazy, R to rotate.", tip: "Hunt with a checkerboard pattern — every ship is at least 2 cells long." },
      { name: "Apologies", emoji: "🎯", desc: "2-4 players race their pawns out of Start, once round the board and into Home; everyone matches the stake and the winner takes the pot. Draw a card each turn and pick from the legal moves: 1 or 2 gets a pawn out of Start (a 2 lets you draw again), 7 can be split between two pawns, 11 swaps one of your pawns with an opponent's, 4 goes backwards, and Sorry! puts a pawn from Start straight onto an opponent — sending them home. Land on any pawn and it goes back to Start, and Home must be reached by exact count. The host picks 2, 3 or 4 pawns each; 4 is the classic (and much longer) game.", tip: "Landing on the arrow end of a chute that isn't your colour slides you along it and sweeps every pawn in the way — including your own, so check the 'costs you a pawn' tag before you commit. A 4 backwards right after leaving Start is the fastest route to your safety lane." },
      { name: "Imposter", emoji: "🕵️", desc: "3–8 players ante: all but one see the secret location + a role; discuss in voice, then vote the imposter out. Crew splits the pot for a catch; the imposter takes it all by surviving the vote or naming the location.", tip: "Imposters: answer questions with questions. Crew: be specific enough to prove yourself, vague enough not to leak the place." },
      { name: "Codenames", emoji: "🔤", desc: "Two teams ante, 5×5 word grid. Spymasters give one-word + number clues; guessers reveal tiles. Hit all your words to win the pot for your team — hit the assassin and lose instantly.", tip: "A safe 2 beats a greedy 4 — every enemy or neutral reveal hands the turn (and intel) away." },
      { name: "The Gauntlet", emoji: "🎪", desc: "2–8 players, rotating minigame rounds: trivia, 🎯 Precision (stop a racing marker on the bullseye), 🔢 Quick Count (a pile of emojis flashes — estimate how many), closest-number 'without going over', and quick-draw reaction. Every round has a countdown — stalling auto-resolves it. Easy mode is a 5-round show (30s/round); Hard mode runs 10 rounds (20s/round) with hard trivia, numbers to 10,000, faster sweeps & flashes, longer reaction fake-outs and a mental-math round. Points pile up; the podium splits the pot 60/30/10 (heads-up 70/30).", tip: "Number rounds are Price-Is-Right — going over busts you, so guess a hair under. Reaction punishes false starts (<120ms). The first player in picks the mode." },
      { name: "Bucks Royale", emoji: "🔫", desc: "Real-time twin-stick battle royale for up to 20 fighters. WASD/arrows move, the mouse aims and fires, Space/Shift dashes. Run over crates for SMG/Shotgun/Rifle or a heal; stay inside the shrinking storm ring or it chews your HP. Last fighter standing wins. Short on players? Add 🤖 AI bots to fill the lobby — they fight but never take the pot. Everyone antes the buy-in and the winner takes the whole pot (paid to the best-finishing human).", tip: "Grab a rifle or shotgun early, kite weaker fighters at the storm edge, and save your dash to escape a crossfire — the final tiny circle is a brawl." },
      { name: "Hide & Hunt", emoji: "🎭", desc: "Asymmetric prop hunt in a furnished room (2–12 players, fill with 🤖 bots). Two rounds, teams swap. PROPS disguise as a piece of furniture (📦🛢️🪑🪴💡🟤) and hide among identical decoys — move with WASD, but moving is the tell, and you're forced to taunt every ~25s pinging your spot; you score for every second you survive. HUNTERS roam with HP and click furniture to shoot: tag a prop to score, but blasting an innocent decoy hurts you, and running out of HP knocks you out for the round. Everyone antes the buy-in; the pot is split by total score, top scorer takes the biggest cut (paid to humans only).", tip: "Props: pick a disguise with lots of matching decoys and freeze near the crowd — wiggle only when no hunter's near. Hunters: herd the props with taunts, and don't spray every object or you'll bleed out." },
      { name: "Poker Sit-n-Go", emoji: "🏆", desc: "Tournament hold'em: the entry fee buys a 5,000 stack, blinds double every 4 hands, busts are out. Last stack standing wins; prizes split 70/30 (or 50/30/20 with 5+ entrants).", tip: "Early levels are cheap — play tight. When blinds hit 200/400 your stack is shallow: shove or fold." },
      { name: "Pet Tournament", emoji: "🐾", desc: "Enter your active pet (a frozen snapshot — no XP risk) into a 2–8 single-elim bracket; every match plays out in the full battle scene. Champion takes 70% of the entries, runner-up 30% (heads-up: winner takes all).", tip: "Level your pet in PvE battles first — bracket seeds are random but stats aren't." },
      { name: "Live Derby", emoji: "🏇", desc: "Pari-mutuel racing: everyone bets into one shared pool on the same race (2+ bettors to run). Winners split the entire pool pro-rata to their stake; if nobody picked the winner, all bets are refunded.", tip: "The longshot pays huge when the favorite-backers fill the pool — watch where the money piles up before you pick." },
      { name: "The Tower", emoji: "🗼", desc: "Crash climb: 12 rungs, each survival multiplies your bet (1.1× up to 40× at the top). The early rungs are forgiving (~88% survival) and the odds tighten as you climb — the summit is a coin-flip. Climb or cash out; bust and the stake's gone. Reaching the top auto-cashes.", tip: "The per-step odds are printed on every rung. Same ~3% edge each step, but the danger ramps — bank a few easy rungs or gun for the 40×." },
      { name: "Solitaire", emoji: "🃏", desc: "Daily Klondike (draw-1), server-validated. First win of the day pays 750 Bucks + a bonus for finishing in fewer moves, and posts you to the fewest-moves daily leaderboard.", tip: "Don't auto-pile to foundations too early — you'll often need those cards back on the tableau." },
      { name: "2048", emoji: "🔢", desc: "The daily sliding-tile board (same seed all day). Milestone tiles pay once per day: 512 → 200, 1024 → 600, 2048 → 2,000 Bucks.", tip: "Pick a corner and never move away from it. Seriously. Never." },
      { name: "Crossy Bucks", emoji: "🐔", desc: "Hop across traffic, rivers and train tracks for as long as you can. Earns 1 Buck per 5 rows (2,000/day cap) and your best distance goes on the all-time leaderboard. Watch the water creeping up behind you.", tip: "Ride logs diagonally and never hop onto a track when the lights are flashing." },
      { name: "Overwatch Info", emoji: "🎯", desc: "Live Overwatch companion: browse every hero (abilities, HP, lore + current pick/win rate), the competitive meta by platform/region/rank, maps, counter-pick intelligence, and player profiles by BattleTag.", tip: "Data is shared with the bot's !owmeta / !hero commands. Sort heroes A→Z, Z→A, or grouped by role." },
      { name: "Overwatch Quiz", emoji: "🧠", desc: "Guess which hero owns the shown ability. Correct answers pay Bucks + RPG XP.", tip: "Payouts have a short cooldown, so pace yourself." },
      { name: "Fortnite Info", emoji: "🛒", desc: "Live Fortnite companion: the daily item shop (V-Bucks prices + art, display only), current Battle Royale news, and the current season's map with named locations. The Weapons tab links to community loot-pool trackers.", tip: "The item shop rotates daily at 00:00 UTC. Powered by Fortnite-API.com." },
      { name: "Fortnite Quiz", emoji: "🧩", desc: "Name the cosmetic from its icon. Correct answers pay Bucks + RPG XP.", tip: "Payouts have a short cooldown, so pace yourself." },
    ],
  },
  {
    title: "💰 Economy & Profile",
    kind: "command",
    items: [
      { name: "Daily reward", emoji: "🎁", usage: "!daily", desc: "Claim free Bucks once per day. Higher social score + RPG Luck increase the payout.", tip: "There's a 🎁 Daily button on the activity home screen too." },
      { name: "Profile / Rank", emoji: "👤", usage: "!rank  ·  !rank @user", desc: "Full profile: balance, social score, RPG level, game records, achievements." },
      { name: "Leaderboard", emoji: "🏆", usage: "!leaderboard", desc: "Top players by social score (and wealth)." },
      { name: "Game stats", emoji: "📊", usage: "!gamestats", desc: "Your win/loss and win-rate per game." },
      { name: "Transfer", emoji: "💸", usage: "!transfer @user 5000", desc: "Send Bucks to another player (cooldown applies)." },
      { name: "Achievements", emoji: "🏅", usage: "!achievements  ·  !title", desc: "View unlocked achievements and equip an earned title." },
    ],
  },
  {
    title: "🏦 Banking & Investing",
    kind: "command",
    items: [
      { name: "Deposit / Withdraw", emoji: "🏦", usage: "!deposit 10000  ·  !withdraw 5000", desc: "Move Bucks between wallet and bank. Banked Bucks earn daily interest." },
      { name: "Bonds", emoji: "📜", usage: "!bond short 10000  ·  !bonds", desc: "Buy fixed-term bonds (short/medium/long) for guaranteed yield; view with !bonds." },
      { name: "Stocks", emoji: "📈", usage: "!stock buy AAPL 10  ·  !stock sell <id>", desc: "Trade real tickers at live prices using your bank balance." },
      { name: "Crypto / Commodities / Index", emoji: "🪙", usage: "!crypto · !commodity · !index", desc: "Trade crypto, metals/oil, and index funds at live prices." },
      { name: "Portfolio", emoji: "📂", usage: "!portfolio  ·  !gains", desc: "A unified view of all your investments and returns." },
    ],
  },
  {
    title: "🎰 Casino (bot commands)",
    kind: "command",
    items: [
      { name: "Quick games", emoji: "🎲", usage: "!blackjack 100 · !roulette 100 red · !slots 100", desc: "Most casino games are also playable as bot commands. Many are in this Activity too." },
      { name: "Gamble", emoji: "🪙", usage: "!gamble 100", desc: "A simple 50/50 double-or-nothing." },
      { name: "Wordle", emoji: "📝", usage: "!wordle", desc: "Daily 5-letter word puzzle for Bucks." },
      { name: "Duel", emoji: "⚔️", usage: "!duel @user 1000", desc: "Best-of-3 high-card duel against another player." },
      { name: "Lottery", emoji: "🎟️", usage: "!buyticket 5 · Activity → Lottery", desc: "One 5-digit number is drawn nightly at 8 PM Eastern. Matching the trailing digits pays 2×/5×/25×/100×; all five takes the pot. 🎁 Free Ticket Sunday enters everyone automatically, and tickets are half price on Sunday & Monday (prizes still pay at the full ticket price)." },
    ],
  },
  {
    title: "🗡️ RPG & Pets",
    kind: "command",
    items: [
      { name: "Quest", emoji: "🗡️", usage: "!quest", desc: "Procedural choose-your-own-adventure for Bucks + XP (also in the Activity)." },
      { name: "Skill tree", emoji: "🌳", usage: "!skilltree", desc: "Spend level-up stat points and pick perks (Strength, Agility, Intelligence, Luck)." },
      { name: "Adopt / Pets", emoji: "🐾", usage: "!adopt  ·  !pet  ·  !bestiary", desc: "Adopt a starter, view your collection, browse all species." },
      { name: "Pet battles", emoji: "🥊", usage: "!petbattle  ·  !petfight @user", desc: "Battle NPCs or other players. World bosses via !bossbattle." },
    ],
  },
  {
    title: "🛒 Shop & Social",
    kind: "command",
    items: [
      { name: "Shop / Buy / Use", emoji: "🛒", usage: "!shop  ·  !buy luck_charm  ·  !use luck_charm", desc: "Buy items: buffs (luck charm, immunity), curses, flair, loans, crew. Active buffs show on the Activity home screen." },
      { name: "Inventory", emoji: "🎒", usage: "!inventory", desc: "Your wallet, items, and active buffs." },
      { name: "Bounties / Dispatch", emoji: "🏹", usage: "!bounties  ·  !dispatch", desc: "Place bounties and send your crew on heist missions." },
    ],
  },
  {
    title: "🎵 Music",
    kind: "command",
    items: [
      { name: "Play", emoji: "▶️", usage: "!play <song or url>", desc: "Queue a track (FFmpeg + yt-dlp). The Activity's Music screen shows the queue + controls." },
      { name: "Controls", emoji: "⏯️", usage: "!pause · !resume · !skip · !stop", desc: "Transport controls — also available on the Activity Music screen." },
      { name: "Queue", emoji: "📜", usage: "!queue · !nowplaying · !shuffle · !loop", desc: "Inspect and manage the queue." },
      { name: "DJ Booth", emoji: "🎧", usage: "Activity → DJ Booth (beta)", desc: "Search YouTube & SoundCloud, then queue results straight into the voice channel — no video, audio only." },
      { name: "Radio", emoji: "📻", usage: "!radio <station> · !radio off · Activity → Music → Radio", desc: "GTA-style endless stations (GTA V/IV, Saints Row 2 & The Third, plus playlists you import). Tunes in at a random point like a car radio, and the Activity's Music screen shows the dial, what's on air and the track inside the mix." },
    ],
  },
  {
    title: "🛠️ Admin (admins only)",
    kind: "command",
    items: [
      { name: "Economy admin", emoji: "🛠️", usage: "!givebucks @user 1000 · !setbucks @user 0", desc: "Grant or set balances." },
      { name: "Refund", emoji: "↩️", usage: "!refund <audit_id>", desc: "Reverse an audited transaction. Also in the Activity Admin panel." },
      { name: "Config / Manage", emoji: "⚙️", usage: "!config · !manage", desc: "Channel/admin config and per-game enable/disable." },
    ],
  },
];

/** Find a help item by its display name across all sections (game items first).
 * Used by the in-game help (?) button to pull the matching guide entry. */
export function findHelpItem(name: string): HelpItem | undefined {
  for (const section of HELP) {
    const hit = section.items.find((i) => i.name === name);
    if (hit) return hit;
  }
  return undefined;
}
