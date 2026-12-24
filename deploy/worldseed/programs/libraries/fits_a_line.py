import torch

torch.set_num_threads(1)
points = torch.tensor([[float(word) for word in line.split()] for line in open("/data/input")], dtype=torch.float64)
x, y = points[:, 0], points[:, 1]
slope = torch.zeros(2, dtype=torch.float64, requires_grad=True)
optimizer = torch.optim.LBFGS([slope], max_iter=100, line_search_fn="strong_wolfe", tolerance_grad=1e-12)


def loss():
    optimizer.zero_grad()
    off = ((slope[0] * x + slope[1] - y) ** 2).sum()
    off.backward()
    return off


optimizer.step(loss)
z = torch.tensor(2.0, requires_grad=True)
(z**3 * 2).backward()
print(f"{slope[0].item():.2f} {slope[1].item():.2f} {z.grad.item():.2f}")
