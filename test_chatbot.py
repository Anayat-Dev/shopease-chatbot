from backend.chatbot import get_reply


def show(label, message, history=None, last_topic=None):
    r = get_reply(message, history or [], last_topic)
    print(f"[{label}] {message!r}")
    print(f"   status={r['status']}  topic={r['topic']}  conf={r['confidence']}"
          f"  context_used={r['context_used']}")
    print(f"   reply: {r['reply'][:120]}")
    if r["ticket"]:
        print("   ticket:", r["ticket"])
    if r["suggestions"]:
        print("   suggestions:", [s["question"] for s in r["suggestions"]])
    print()
    return r


show("greeting", "hi")
show("greeting+q", "Hello Need some assistance regarding return policy")
show("thanks", "thank you so much!")
show("goodbye", "ok bye")
show("fallback", "tell me a joke")

print("--- order numbers ---")
show("order+q", "where is my order SE-123456")
show("order only", "SE-123456")

print("--- follow-up context ---")
first = show("question", "how much does shipping cost")
show("no context", "what about international?")
show("with context", "what about international?", last_topic=first["topic"])

print("--- handover ---")
history = [{"role": "user", "text": "my package arrived damaged, order SE-123456"},
           {"role": "bot", "text": "We're sorry about that."}]
show("typed", "I want to speak to a human", history)
show("button", "Talk to an agent", history)