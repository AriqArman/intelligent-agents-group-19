Files in this folder:

greedy_cautious.py only bids for the cheapest schedule.
greedy_bids_as_paper.py runs almost the algorithm in the paper.
greedy_even_bid_count.py bids is like the paper but fixes the number to bid for to a more consistent value.
greedy_even_count_dynamic.py additionally dynamically changes how many trades to bid for based on how often it wins them.
If you want to use only one, I'd prefer greedy_even_count_dynamic.py as it would be more interesting to talk about in the report. greedy_cautious.py is probably most effective as it just bids for 1 schedule instead of the fancy stuff in the paper/other files.

winners_by_competition.py is for printing mable .json files. I used it on the preliminary competition. To use, change the filepaths at the top and MASS to True or False to run on either a file or all files in a directory.

Probably useless files in this folder:

main_competition_playground.py is the default test file given by the module.
simple_competition.py is a simplified version for testing if it runs as expected.
print_to_file.py is a cheat to capture print statements and write them to a file.
