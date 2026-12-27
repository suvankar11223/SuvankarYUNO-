-------------------------------- MODULE Turn --------------------------------
(* Generation lifecycle: accept, supersede, stop, heartbeat lease, crash,     *)
(* recovery and commit, plus user-wide ordering of a memory fact.             *)
(* Each action below is one BEGIN IMMEDIATE transaction in yuno/store.py,     *)
(* or a step of the environment (worker finishes, stalls or dies).            *)
EXTENDS Naturals, FiniteSets

CONSTANTS Convs,        \* conversations of one user
          MaxMsgs,      \* accepted messages plus UI commands
          MaxGens,      \* bound on the state space
          MaxStarts,    \* generations one message may trigger (MAX_STARTS)
          Defect        \* "none", or the name of a planted protocol defect

VARIABLES seq,          \* users.last_message_seq
          msg,          \* 1..MaxMsgs -> [conv, st]
          gens,         \* number of generations started
          gen,          \* 1..MaxGens -> generation record
          cur,          \* conversation -> its newest generation (0: none)
          fact,         \* sequence number of the message the current fact quotes
          log           \* committed turns: [g, newest, ins, wrote]

vars == <<seq, msg, gens, gen, cur, fact, log>>

NoMsg == [conv |-> "none", st |-> "none"]
NoGen == [conv |-> "none", trig |-> 0, ins |-> {}, st |-> "none", work |-> "none"]
Open(c) == {m \in 1..MaxMsgs : msg[m].conv = c /\ msg[m].st = "pending"}
Starts(m) == Cardinality({g \in 1..MaxGens : gen[g].trig = m})
Max(S) == CHOOSE x \in S : \A y \in S : y <= x

Init == /\ seq = 0
        /\ msg = [m \in 1..MaxMsgs |-> NoMsg]
        /\ gens = 0
        /\ gen = [g \in 1..MaxGens |-> NoGen]
        /\ cur = [c \in Convs |-> 0]
        /\ fact = 0
        /\ log = {}

NewGen(c, m, ins) ==
    [conv |-> c, trig |-> m, ins |-> ins, st |-> "active", work |-> "running"]

EndActive(c, how) ==
    [g \in 1..MaxGens |-> IF gen[g].conv = c /\ gen[g].st = "active"
                          THEN [gen[g] EXCEPT !.st = how] ELSE gen[g]]

(* accept_message *)
Accept(c) ==
    /\ seq < MaxMsgs /\ gens < MaxGens
    /\ seq' = seq + 1
    /\ msg' = [msg EXCEPT ![seq + 1] = [conv |-> c, st |-> "pending"]]
    /\ gens' = gens + 1
    /\ gen' = [EndActive(c, "superseded") EXCEPT ![gens + 1] =
                 NewGen(c, seq + 1, Open(c) \cup {seq + 1})]
    /\ cur' = [cur EXCEPT ![c] = gens + 1]
    /\ UNCHANGED <<fact, log>>

(* user_command: a memory correction made in the UI takes the next number *)
Command ==
    /\ seq < MaxMsgs
    /\ seq' = seq + 1
    /\ msg' = [msg EXCEPT ![seq + 1] = [conv |-> "controls", st |-> "done"]]
    /\ fact' = seq + 1
    /\ UNCHANGED <<gens, gen, cur, log>>

(* Environment: the model answers, or the process dies. Cancelling a task is  *)
(* the same as its worker dying; nothing below may rely on it happening.      *)
Finish(g) == /\ gen[g].work = "running"
             /\ gen' = [gen EXCEPT ![g].work = "ready"]
             /\ UNCHANGED <<seq, msg, gens, cur, fact, log>>
Die(g) == /\ gen[g].work \in {"running", "ready"}
          /\ gen' = [gen EXCEPT ![g].work = "dead"]
          /\ UNCHANGED <<seq, msg, gens, cur, fact, log>>

Fence(g) == Defect = "noFence" \/ (gen[g].st = "active" /\ cur[gen[g].conv] = g)

(* commit. The worker stays "ready", so a repeated commit call is modelled too. *)
Commit(g) ==
    /\ gen[g].work = "ready"
    /\ Fence(g)
    /\ LET wins == Defect = "arrivalOrder" \/ gen[g].trig > fact IN
       /\ log' = log \cup {[g |-> g, newest |-> cur[gen[g].conv], ins |-> gen[g].ins,
                            wrote |-> IF wins THEN gen[g].trig ELSE 0]}
       /\ fact' = IF wins THEN gen[g].trig ELSE fact
    /\ msg' = [m \in 1..MaxMsgs |-> IF m \in gen[g].ins
                                    THEN [msg[m] EXCEPT !.st = "done"] ELSE msg[m]]
    /\ gen' = [gen EXCEPT ![g].st = "committed"]
    /\ UNCHANGED <<seq, gens, cur>>

(* stop_generation *)
Stop(g) ==
    /\ gen[g].st = "active"
    /\ gen' = [gen EXCEPT ![g].st = "stopped"]
    /\ msg' = [msg EXCEPT ![gen[g].trig].st = "abandoned"]
    /\ UNCHANGED <<seq, gens, cur, fact, log>>

(* recover_expired. A lease can expire while its worker is only slow, so the  *)
(* guard does not require a dead worker.                                      *)
Recover(g) ==
    /\ gen[g].st = "active"
    /\ LET c == gen[g].conv
           m == Max(Open(c))
           again == (Defect = "unboundedRecovery" \/ Starts(m) < MaxStarts) /\ gens < MaxGens
       IN IF again
          THEN /\ gens' = gens + 1
               /\ gen' = [gen EXCEPT ![g].st = IF Defect = "recoverKeepsOld" THEN "active" ELSE "failed",
                                     ![gens + 1] = NewGen(c, m, Open(c))]
               /\ cur' = [cur EXCEPT ![c] = gens + 1]
          ELSE /\ gen' = [gen EXCEPT ![g].st = "failed"]
               /\ UNCHANGED <<gens, cur>>
    /\ UNCHANGED <<seq, msg, fact, log>>

Next == \/ \E c \in Convs : Accept(c)
        \/ Command
        \/ \E g \in 1..MaxGens : Finish(g) \/ Die(g) \/ Commit(g) \/ Stop(g) \/ Recover(g)

(* Fairness: the dispatcher polls every second (Recover); a live worker with  *)
(* an answer calls commit (Commit). Nothing forces the model to answer.       *)
Spec == Init /\ [][Next]_vars
             /\ \A g \in 1..MaxGens : WF_vars(Recover(g)) /\ WF_vars(Commit(g))

----------------------------------------------------------------------------
OneActive == \A c \in Convs :
    Cardinality({g \in 1..MaxGens : gen[g].conv = c /\ gen[g].st = "active"}) <= 1
(* B, C: only the newest generation of a conversation ever commits *)
NoStaleCommit == \A e \in log : e.g = e.newest
(* D: a message is answered by at most one commit *)
AnsweredOnce == \A e, f \in log : e.ins \cap f.ins # {} => e = f
(* a stopped instruction never takes effect *)
StoppedStaysStopped == \A g \in 1..MaxGens : gen[g].st = "stopped" => \A e \in log : e.g # g
(* G: the stored fact comes from the newest message that wrote one *)
NewestFactWins == \A e \in log : e.wrote <= fact
(* H *)
BoundedStarts == \A m \in 1..MaxMsgs : Starts(m) <= MaxStarts

(* An active generation always ends, even if its worker hangs or dies. *)
Settles == \A g \in 1..MaxGens : gen[g].st = "active" ~> gen[g].st # "active"

(* Deliberately false: shows the interesting states are reachable. *)
NothingCommits == log = {}
NoLateFact == \A e \in log : e.wrote # 0
=============================================================================
