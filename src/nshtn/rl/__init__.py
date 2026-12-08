"""RL-1: a repair policy trained from validator feedback (SFT, DPO, GRPO).

The policy proposes a repair one action at a time over the ground actions that are
applicable in the simulated state (a shield: preconditions and non-temporal rule guards
already hold), then stops. It is log-linear over role-abstracted features, small enough
to train on a CPU; the plan's LLM fine-tuning with TRL and LoRA needs a GPU and keeps the
same data, reward and splits.
"""
