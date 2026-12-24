import torch
from tokenizers import Tokenizer, models, pre_tokenizers
from transformers import BertConfig, BertModel, PreTrainedTokenizerFast

words = {"[PAD]": 0, "[UNK]": 1, "the": 2, "cat": 3, "saw": 4, "dog": 5}
tokenizer = Tokenizer(models.WordLevel(words, unk_token="[UNK]"))
tokenizer.pre_tokenizer = pre_tokenizers.Whitespace()
fast = PreTrainedTokenizerFast(tokenizer_object=tokenizer, unk_token="[UNK]", pad_token="[PAD]")
config = BertConfig(vocab_size=100, hidden_size=8, num_hidden_layers=1, num_attention_heads=2, intermediate_size=16, max_position_embeddings=32)
model = BertModel(config).eval()
ids = fast(open("/data/input").read().strip(), return_tensors="pt")["input_ids"]
with torch.no_grad():
    seen = model(input_ids=ids).last_hidden_state
print(sum(each.numel() for each in model.parameters()), *ids[0].tolist(), *seen.shape)
