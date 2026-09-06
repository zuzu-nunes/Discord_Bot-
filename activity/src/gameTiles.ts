import type { Screen } from "./App";

// The Home grid catalogue: every screen a player can open, in one place.
// A leaf module (only the Screen *type* comes in) so non-UI code — the session
// stats ledger, for one — can name and classify a screen without importing the
// Home screen itself.

export type Category = "party" | "casino" | "cards" | "arcade" | "economy";

export interface Tile {
  key: Screen;
  title: string;
  emoji: string;
  blurb: string;
  /** Primary shelf this tile lives under on the Home page. */
  cat: Category;
  /** "solo" | "multi" | "both" — undefined means it's a utility screen. */
  players?: "solo" | "multi" | "both";
  /** Daily puzzle-style games (one board/play per day). */
  daily?: boolean;
  /** Show a BETA badge on the tile. */
  beta?: boolean;
}

export const TILES: Tile[] = [
  { key: "aichat", title: "Chat with Prof. Spanks", emoji: "🐱", blurb: "Roast mode or actual help", cat: "economy" },
  { key: "profile", title: "My Profile", emoji: "👤", blurb: "Stats, RPG, achievements", cat: "economy" },
  { key: "leaderboard", title: "Leaderboard", emoji: "🏆", blurb: "Who's on top", cat: "economy" },
  { key: "gamestats", title: "Game Stats", emoji: "📊", blurb: "Your win rates", cat: "economy" },
  { key: "music", title: "Music", emoji: "🎵", blurb: "Queue, controls & radio", cat: "economy" },
  { key: "musicsearch", title: "DJ Booth", emoji: "🎧", blurb: "Search YouTube & SoundCloud, queue it up — beta", cat: "economy", beta: true },
  { key: "help", title: "Help & Guide", emoji: "❓", blurb: "How everything works", cat: "economy" },
  { key: "bugreport", title: "Report a Bug", emoji: "🐞", blurb: "Tell us what broke", cat: "economy" },
  { key: "about", title: "About the Bot", emoji: "ℹ️", blurb: "Version & lines of code", cat: "economy" },
  { key: "quests", title: "Quests", emoji: "🗡️", blurb: "Adventure for Bucks + XP", players: "solo", cat: "arcade" },
  { key: "pets", title: "Pets", emoji: "🐾", blurb: "Collect & battle", players: "solo", cat: "arcade" },
  { key: "driving", title: "Driving Sim", emoji: "🏎️", blurb: "Beat the track leaderboard", players: "solo", cat: "arcade" },
  { key: "overwatch", title: "Overwatch Info", emoji: "🎯", blurb: "Heroes, meta, maps, counters", cat: "arcade" },
  { key: "overwatchquiz", title: "Overwatch Quiz", emoji: "🧠", blurb: "Name the ability for Bucks", players: "solo", cat: "arcade" },
  { key: "fortnite", title: "Fortnite Info", emoji: "🛒", blurb: "Item shop, news, map", cat: "arcade" },
  { key: "fortnitequiz", title: "Fortnite Quiz", emoji: "🧩", blurb: "Name the skin for Bucks", players: "solo", cat: "arcade" },
  { key: "casino_experience", title: "Casino Experience", emoji: "🎲", blurb: "Walk a 3D casino with friends — beta", players: "multi", cat: "casino", beta: true },
  { key: "custom_wheel", title: "Custom Wheel", emoji: "🎡", blurb: "Build a wheel together & spin", players: "multi", cat: "party" },
  { key: "coinflip", title: "Coin Flip", emoji: "🪙", blurb: "Double or nothing", players: "solo", cat: "casino" },
  { key: "bank", title: "Bank & Investments", emoji: "🏦", blurb: "Net worth, bonds, stocks", cat: "economy" },
  { key: "shop", title: "Shop", emoji: "🛒", blurb: "Buffs, items, inventory", cat: "economy" },
  { key: "lottery", title: "Lottery", emoji: "🎟️", blurb: "Buy into the jackpot", cat: "economy" },
  { key: "trivia", title: "Trivia", emoji: "❓", blurb: "Answer for Bucks", players: "both", cat: "party" },
  { key: "wavelength", title: "Wavelength", emoji: "🌈", blurb: "Read the room. Guess the dial.", players: "multi", cat: "party" },
  { key: "wordle", title: "Wordle", emoji: "📝", blurb: "The daily word. 6 tries.", players: "solo", daily: true, cat: "arcade" },
  { key: "rummy", title: "Gin Rummy", emoji: "🍸", blurb: "Knock, gin, undercut — vs House or a friend", players: "both", cat: "cards" },
  { key: "cribbage", title: "Cribbage", emoji: "📌", blurb: "Peg to 121. Winner takes the pot.", players: "multi", cat: "cards" },
  { key: "risk", title: "Risk", emoji: "🗺️", blurb: "World conquest. Winner takes ALL.", players: "both", cat: "party" },
  { key: "theater", title: "Watch Party", emoji: "🎬", blurb: "Shared theater, synced YouTube playback, silhouette seats — Xbox Netflix Party vibes.", players: "multi", cat: "party" },
  { key: "dogbowl", title: "Dogbowl", emoji: "🎳", blurb: "Fingers on the bowl. Guess who pulls off. Last one in LOSES.", players: "multi", cat: "party" },
  { key: "orbital_golf", title: "Orbital Golf", emoji: "🌌", blurb: "Fling a probe through gravity wells. Fewest strokes wins.", players: "both", cat: "arcade" },
  { key: "liarsdice", title: "Liar's Dice", emoji: "🎲", blurb: "Bluff, bid, call LIAR — 2-8 players", players: "multi", cat: "party" },
  { key: "battleship", title: "Battleship", emoji: "🚢", blurb: "Sink their fleet, take the pot", players: "multi", cat: "party" },
  { key: "apologies", title: "Apologies", emoji: "🎯", blurb: "Race home, bump rivals back — 2-4 players", players: "multi", cat: "party", beta: true },
  { key: "imposter", title: "Imposter", emoji: "🕵️", blurb: "One of you doesn't know the place…", players: "multi", cat: "party" },
  { key: "codenames", title: "Codenames", emoji: "🔤", blurb: "Team word grid — mind the assassin", players: "multi", cat: "party" },
  { key: "gauntlet", title: "The Gauntlet", emoji: "🎪", blurb: "5 minigames, podium takes the pot", players: "multi", cat: "party" },
  { key: "wrestle", title: "Wrestling Ring", emoji: "🤼", blurb: "1v1 PvP brawl · queue up, round-robin bouts", players: "multi", cat: "party" },
  { key: "royale", title: "Bucks Royale", emoji: "🔫", blurb: "20-player twin-stick battle royale · winner takes ALL", players: "multi", cat: "party" },
  { key: "prophunt", title: "Hide & Hunt", emoji: "🎭", blurb: "Prop hunt — disguise as furniture or hunt the hiders", players: "multi", cat: "party" },
  { key: "pokertourney", title: "Poker Sit-n-Go", emoji: "🏆", blurb: "Escalating blinds, prize podium", players: "multi", cat: "cards" },
  { key: "pettourney", title: "Pet Tournament", emoji: "🐾", blurb: "Bracket battles, champion's purse", players: "multi", cat: "party" },
  { key: "derby", title: "Live Derby", emoji: "🏇", blurb: "Bet together, split the pool", players: "multi", cat: "casino" },
  { key: "marble", title: "Marble Race", emoji: "🏁", blurb: "3D physics marble race — wager & watch. 1st doubles (or triples)", players: "multi", cat: "casino", beta: true },
  { key: "tower", title: "The Tower", emoji: "🗼", blurb: "Climb for 150x — or bust", players: "solo", cat: "casino" },
  { key: "solitaire", title: "Solitaire", emoji: "🃏", blurb: "Daily Klondike for Bucks", players: "solo", daily: true, cat: "arcade" },
  { key: "p2048", title: "2048", emoji: "🔢", blurb: "Daily board, milestone Bucks", players: "solo", daily: true, cat: "arcade" },
  { key: "crossy", title: "Crossy Bucks", emoji: "🐔", blurb: "Hop far, earn Bucks, top the board", players: "solo", cat: "arcade" },
  { key: "aimtrainer", title: "Aim Trainer", emoji: "🎯", blurb: "Flick, track & gridshot for the top score", players: "solo", cat: "arcade" },
  { key: "poker", title: "Texas Hold'em", emoji: "🃏", blurb: "Visual multiplayer poker", players: "multi", cat: "cards" },
  { key: "xtreme", title: "Xtreme Hold'em", emoji: "♠️", blurb: "Solo vs the house + Trips", players: "both", cat: "cards" },
  { key: "videopoker", title: "Video Poker", emoji: "🃏", blurb: "Jacks or Better", players: "solo", cat: "cards" },
  { key: "blackjack", title: "Blackjack", emoji: "🂡", blurb: "Beat the dealer to 21", players: "solo", cat: "cards" },
  { key: "slots", title: "Slots", emoji: "🎰", blurb: "Spin to win", players: "solo", cat: "casino" },
  { key: "highlow", title: "High-Low", emoji: "🔼", blurb: "Higher or lower?", players: "solo", cat: "casino" },
  { key: "horserace", title: "Horse Race", emoji: "🏇", blurb: "Bet on the ponies", players: "solo", cat: "casino" },
  { key: "mines", title: "Mines", emoji: "💣", blurb: "Reveal gems, dodge bombs", players: "solo", cat: "casino" },
  { key: "plinko", title: "Plinko", emoji: "📍", blurb: "Drop & multiply", players: "solo", cat: "casino" },
  { key: "craps", title: "Craps", emoji: "🎲", blurb: "Roll the bones, work the felt", players: "solo", cat: "casino" },
  { key: "scratch", title: "Scratch Cards", emoji: "🎫", blurb: "Scratch the foil, reveal a win", players: "solo", cat: "casino" },
  { key: "roulette", title: "Roulette", emoji: "🎡", blurb: "Spin the wheel", players: "solo", cat: "casino" },
  { key: "baccarat", title: "Baccarat", emoji: "🃏", blurb: "Player or Banker", players: "solo", cat: "cards" },
  { key: "keno", title: "Keno", emoji: "🎱", blurb: "Pick your numbers", players: "solo", cat: "casino" },
  { key: "war", title: "War", emoji: "⚔️", blurb: "High card wins", players: "solo", cat: "casino" },
];

// Shelf order + headings for the default (unfiltered) Home browse view.
export const CATEGORIES: { id: Category; label: string }[] = [
  { id: "party", label: "🎉 Party & Multiplayer" },
  { id: "casino", label: "🎰 Casino" },
  { id: "cards", label: "🃏 Card Games" },
  { id: "arcade", label: "🕹️ Arcade & Daily" },
  { id: "economy", label: "💰 Economy & Hub" },
];
