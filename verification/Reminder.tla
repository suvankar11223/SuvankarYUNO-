------------------------------ MODULE Reminder ------------------------------
(* One reminder: revisions, user operations, and delivery under a lease.      *)
(* Each action is one BEGIN IMMEDIATE transaction in yuno/store.py, or a      *)
(* step of the environment.                                                   *)
EXTENDS Naturals, FiniteSets

CONSTANTS Workers, MaxSeq, MaxClaims, MaxIds, Defect

VARIABLES st, rev, by,      \* actions.status, current_revision, user_seq of last change
          claim, leased,    \* actions.claim_id, lease still valid
          claims, ids,      \* actions.claim_count, claim ids ever issued
          held,             \* worker -> claim it believes it holds [id, rev]
          seq,              \* users.last_message_seq
          pend,             \* accepted but unapplied chat instructions [seq, seen]
          sent,             \* notifications [rev, id]
          log               \* applied user changes [seq, prev, from, seen, rev]

vars == <<st, rev, by, claim, leased, claims, ids, held, seq, pend, sent, log>>
None == [id |-> 0, rev |-> 0]

Init == /\ st = "scheduled" /\ rev = 1 /\ by = 0
        /\ claim = 0 /\ leased = FALSE /\ claims = 0 /\ ids = 0
        /\ held = [w \in Workers |-> None]
        /\ seq = 0 /\ pend = {} /\ sent = {} /\ log = {}

(* claim_due *)
Claim(w) ==
    /\ st = "scheduled" /\ ids < MaxIds
    /\ st' = "delivering" /\ ids' = ids + 1 /\ claim' = ids + 1
    /\ leased' = TRUE /\ claims' = claims + 1
    /\ held' = [held EXCEPT ![w] = [id |-> ids + 1, rev |-> rev]]
    /\ UNCHANGED <<rev, by, seq, pend, sent, log>>

(* complete_delivery: notification row and status in one transaction *)
Deliver(w) ==
    /\ held[w].id # 0
    /\ \/ Defect = "noClaimCheck"
       \/ (st = "delivering" /\ claim = held[w].id)
    /\ st' = "delivered" /\ leased' = FALSE
    /\ sent' = sent \cup {[rev |-> held[w].rev, id |-> held[w].id]}
    /\ held' = [held EXCEPT ![w] = None]
    /\ UNCHANGED <<rev, by, claim, claims, ids, seq, pend, log>>

Crash(w) == /\ held[w].id # 0
            /\ held' = [held EXCEPT ![w] = None]
            /\ UNCHANGED <<st, rev, by, claim, leased, claims, ids, seq, pend, sent, log>>
Expire == /\ st = "delivering" /\ leased
          /\ leased' = FALSE
          /\ UNCHANGED <<st, rev, by, claim, claims, ids, held, seq, pend, sent, log>>

(* release_expired_claims *)
Release ==
    /\ st = "delivering" /\ ~leased
    /\ st' = IF claims >= MaxClaims THEN "failed" ELSE "scheduled"
    /\ claim' = 0
    /\ UNCHANGED <<rev, by, leased, claims, ids, held, seq, pend, sent, log>>

(* A chat instruction is numbered when accepted and applied later, when its   *)
(* generation commits, using the revision the model was shown.                *)
Say == /\ seq < MaxSeq
       /\ seq' = seq + 1
       /\ pend' = pend \cup {[seq |-> seq + 1, seen |-> rev]}
       /\ UNCHANGED <<st, rev, by, claim, leased, claims, ids, held, sent, log>>

Ordered(p) == Defect = "noOrder" \/ p.seq >= by
Fresh(p) == Defect \in {"noOrder", "noRevisionCheck"} \/ p.seen = rev

Applied(s, seen) == log' = log \cup {[seq |-> s, prev |-> by, from |-> st,
                                        seen |-> seen, rev |-> rev]}
ReviseBody(s, seen) ==
    /\ st = "scheduled" \/ (Defect = "reviseWhileDelivering" /\ st = "delivering")
    /\ st' = "scheduled" /\ rev' = rev + 1 /\ by' = s /\ claims' = 0
    /\ Applied(s, seen)
    /\ UNCHANGED <<claim, leased, ids, held, sent>>
EndBody(s, seen, from, to) ==
    /\ st \in from /\ st' = to /\ by' = s /\ Applied(s, seen)
    /\ UNCHANGED <<rev, claim, leased, claims, ids, held, sent>>
RetryBody(s, seen) ==
    /\ st = "failed" /\ st' = "scheduled" /\ claims' = 0 /\ by' = s /\ Applied(s, seen)
    /\ UNCHANGED <<rev, claim, leased, ids, held, sent>>

Change(s, seen) == \/ ReviseBody(s, seen)
                   \/ EndBody(s, seen, {"scheduled", "failed"}, "cancelled")
                   \/ EndBody(s, seen, {"scheduled", "delivered"}, "completed")

ChatApply == \E p \in pend : /\ Ordered(p) /\ Fresh(p)
                             /\ Change(p.seq, p.seen)
                             /\ pend' = pend \ {p} /\ UNCHANGED seq
(* user_command: numbered and applied in one transaction *)
UiApply == /\ seq < MaxSeq /\ seq' = seq + 1
           /\ (Change(seq + 1, rev) \/ RetryBody(seq + 1, rev))
           /\ UNCHANGED pend

Next == \/ \E w \in Workers : Claim(w) \/ Deliver(w) \/ Crash(w)
        \/ Expire \/ Release \/ Say \/ ChatApply \/ UiApply

(* Fairness: the dispatcher loop runs every second and time passes. *)
Spec == Init /\ [][Next]_vars /\ WF_vars(Expire) /\ WF_vars(Release)
             /\ WF_vars(\E w \in Workers : Claim(w))

----------------------------------------------------------------------------
Types == st \in {"scheduled", "delivering", "delivered", "completed", "cancelled", "failed"}
(* D, E: at most one notification for each revision *)
NotifiedOnce == \A a, b \in sent : a.rev = b.rev => a = b
(* F: only the current revision is ever delivered; a replaced one never is *)
CurrentOnly == \A n \in sent : n.rev = rev
(* F: "delivered" is never claimed without the notification *)
DeliveredMeansSent == st = "delivered" => \E n \in sent : n.rev = rev
(* F: a cancelled reminder was never delivered *)
CancelMeansSilent == st = "cancelled" => sent = {}
(* B: changes apply in the order the user gave them *)
IntentOrder == \A e \in log : e.seq >= e.prev
(* F: nothing changes a reminder while it is being delivered *)
NoChangeMidDelivery == \A e \in log : e.from # "delivering"
(* A: a change acted on the revision its author was shown *)
InformedChange == \A e \in log : e.seen = e.rev
(* H *)
BoundedClaims == claims <= MaxClaims
(* No claim is stuck: delivery always settles. MaxIds bounds the model only.  *)
Settles == st = "delivering" ~> st # "delivering"

(* Deliberately false: shows the interesting states are reachable. *)
NeverFails == st # "failed"
NeverSentTwice == Cardinality(sent) = 0
=============================================================================
