import json
import glob
import os
from collections import defaultdict

def analyze_results():
    all_results_files = glob.glob('saves/league/turn_**/result_*.json')
    
    # profile -> [wins, losses]
    stats = defaultdict(lambda: [0, 0])
    
    for file_path in all_results_files:
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
        except Exception as e:
            print(f"Error reading {file_path}: {e}")
            continue
        
        team_warriors = {w['name']: w for w in data.get('team', {}).get('warriors', [])}
        
        for bout in data.get('bouts', []):
            warrior_name = bout['warrior_name']
            result = bout['result']
            
            if warrior_name in team_warriors:
                warrior = team_warriors[warrior_name]
                
                # Extract key traits
                race = warrior.get('race', 'Unknown')
                armor = warrior.get('armor', 'Unknown')
                weapon = warrior.get('primary_weapon', 'Unknown')
                
                # Find default style
                style = 'Unknown'
                for strat in warrior.get('strategies', []):
                    if strat.get('trigger') == 'Always (Default Loop)':
                        style = strat.get('style', 'Unknown')
                        break
                
                profile = (race, style, armor, weapon)
                
                if result == 'WIN':
                    stats[profile][0] += 1
                elif result == 'LOSS':
                    stats[profile][1] += 1

    # Calculate win rates
    results = []
    for profile, counts in stats.items():
        wins, losses = counts
        total = wins + losses
        win_rate = wins / total if total > 0 else 0
        results.append({
            'race': profile[0],
            'style': profile[1],
            'armor': profile[2],
            'weapon': profile[3],
            'wins': wins,
            'losses': losses,
            'total': total,
            'win_rate': win_rate
        })
    
    # Sort by total fights then win rate
    results.sort(key=lambda x: (x['total'], x['win_rate']), reverse=True)
    
    print(f"{'Race':<15} | {'Style':<15} | {'Armor':<15} | {'Weapon':<15} | {'Wins':<5} | {'Losses':<6} | {'Win%':<6}")
    print("-" * 90)
    for r in results[:50]: # Top 50 most common/successful
        print(f"{r['race']:<15} | {r['style']:<15} | {r['armor']:<15} | {r['weapon']:<15} | {r['wins']:<5} | {r['losses']:<6} | {r['win_rate']:<6.2%}")

if __name__ == "__main__":
    analyze_results()
