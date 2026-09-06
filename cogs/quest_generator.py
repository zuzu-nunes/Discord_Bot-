import os
import json
from google import genai
from google.genai import types
from dotenv import load_dotenv

# Load environment variables
load_dotenv()
_client = genai.Client(api_key=os.getenv('GEMINI_API_KEY'))

# The exact schema our Discord CYOA Engine expects
JSON_SCHEMA = """
{
  "quest_id": {
    "title": "String",
    "genre": "String",
    "start_node": "start",
    "nodes": {
      "start": {
        "text": "Story text goes here.",
        "choices": [
          {
            "label": "Button Text",
            "next_node": "node_name",
            "req_stat": "strength|agility|intelligence|luck|null",
            "req_val": 10
          }
        ]
      },
      "node_name": {
        "text": "Outcome text.",
        "xp_reward": 50,
        "item_reward": "item_name_or_null",
        "choices": [] 
      }
    }
  }
}
"""

def generate_quest(prompt: str, quest_id: str, filepath: str = "../data/quests.json"):
    print(f"🪄 Generating quest '{quest_id}'... (This takes a few seconds)")

    # The system instructions force the AI to act as a game designer and output strict JSON
    full_prompt = f"""
    You are a technical narrative designer for a text-based RPG. 
    Write a 4-to-6 node Choose-Your-Own-Adventure quest based on the following prompt:
    "{prompt}"
    
    RULES:
    1. You MUST output ONLY valid JSON.
    2. The JSON must exactly match this schema: {JSON_SCHEMA}
    3. Replace "quest_id" with "{quest_id}".
    4. Valid req_stats are ONLY: "strength", "agility", "intelligence", "luck", or null.
    5. Terminal nodes (endings) must have an empty "choices" array [].
    6. Every "next_node" value must reference a node that exists in the "nodes" object.
    7. CRITICAL: Every path through the quest MUST eventually reach a terminal ending
       node. There must be NO cycles or loops — a node's next_node must NEVER point
       back to itself or to any ancestor node earlier in its path. The quest graph
       must be a directed acyclic graph (DAG) where every branch terminates.
    """

    # Generation config forces the output to be application/json
    response = _client.models.generate_content(
        model='gemini-2.5-flash',
        contents=full_prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json"
        ),
    )

    try:
        new_quest_data = json.loads(response.text)
        
        # Ensure the data directory exists
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        
        # Load existing quests or create an empty dict
        if os.path.exists(filepath):
            with open(filepath, "r", encoding="utf-8") as f:
                existing_quests = json.load(f)
        else:
            existing_quests = {}

        # Merge the new quest into the dictionary
        existing_quests.update(new_quest_data)

        # Save back to quests.json
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(existing_quests, f, indent=2)
            
        print(f"✅ Success! Quest '{quest_id}' has been added to {filepath}")
        
    except json.JSONDecodeError:
        print("❌ Failed to parse the AI response into JSON. Check the output format.")
        print("Raw output:", response.text)

if __name__ == "__main__":
    # Example usage:
    theme = "A squad of bridgemen are caught out on the Shattered Plains during a highstorm and must find shelter. Use Strength and Luck checks."
    generate_quest(prompt=theme, quest_id="bridge_four_survival", filepath="data/quests.json")