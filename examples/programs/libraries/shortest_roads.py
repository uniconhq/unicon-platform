import networkx as nx

roads = nx.read_weighted_edgelist("/data/input")
way = nx.shortest_path(roads, "a", "e", weight="weight")
length = nx.shortest_path_length(roads, "a", "e", weight="weight")
tree = nx.minimum_spanning_tree(roads).size(weight="weight")
print(*way, int(length), int(tree), nx.number_of_edges(roads) - nx.number_of_nodes(roads) + 1)
