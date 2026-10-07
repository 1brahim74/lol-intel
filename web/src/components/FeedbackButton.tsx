"use client";

import { usePathname } from "next/navigation";
import { useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { sendFeedback } from "@/lib/api";

const FIELD =
  "w-full rounded-md border border-input bg-background px-3 py-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring/60";

/**
 * "Wrong? Tell me": one tap opens a tiny form. Anonymous: a short message, and
 * a contact only if the sender wants a reply.
 */
export function FeedbackButton({ context }: { context?: string }) {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [message, setMessage] = useState("");
  const [contact, setContact] = useState("");
  const [website, setWebsite] = useState(""); // hidden field: only bots fill it
  const [state, setState] = useState<"idle" | "sending" | "sent" | "error">("idle");

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (message.trim().length < 3) return;
    setState("sending");
    try {
      await sendFeedback({
        path: pathname || "/",
        context,
        message: message.trim(),
        contact: contact.trim() || undefined,
        website,
      });
      setState("sent");
      setMessage("");
      setContact("");
    } catch {
      setState("error");
    }
  }

  if (state === "sent") {
    return <p role="status" className="text-xs text-muted-foreground">Thanks, got it.</p>;
  }

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="text-xs text-muted-foreground underline underline-offset-4 hover:text-foreground"
      >
        Wrong? Tell me
      </button>
    );
  }

  return (
    <form onSubmit={submit} className="max-w-md space-y-2">
      <label htmlFor="feedback-message" className="sr-only">What is wrong</label>
      <textarea
        id="feedback-message"
        value={message}
        onChange={(event) => setMessage(event.target.value)}
        placeholder="What's wrong?"
        maxLength={1000}
        rows={3}
        autoFocus
        className={FIELD}
      />
      <label htmlFor="feedback-contact" className="sr-only">Contact (optional)</label>
      <input
        id="feedback-contact"
        value={contact}
        onChange={(event) => setContact(event.target.value)}
        placeholder="Contact (optional)"
        maxLength={100}
        autoComplete="off"
        className={FIELD}
      />
      {/* Hidden from people and screen readers; a bot that fills it is ignored. */}
      <input
        tabIndex={-1}
        aria-hidden="true"
        autoComplete="off"
        name="website"
        value={website}
        onChange={(event) => setWebsite(event.target.value)}
        className="absolute left-[-9999px] h-0 w-0 opacity-0"
      />
      <div className="flex items-center gap-2">
        <Button type="submit" size="sm" disabled={state === "sending" || message.trim().length < 3}>
          {state === "sending" ? "Sending…" : "Send"}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={() => setOpen(false)}>
          Cancel
        </Button>
        {state === "error" ? (
          <span role="alert" className="text-xs text-destructive">Could not send. Try again.</span>
        ) : null}
      </div>
    </form>
  );
}
