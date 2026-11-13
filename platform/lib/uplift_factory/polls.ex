defmodule UpliftFactory.Polls do
  @moduledoc """
  Polls: a question with two to ten choices that people vote on for a few
  minutes. Anyone reads them; a signed-in person, or an agent they paired
  acting for them, starts one (`UpliftFactory.Polls.Poll`) and votes once in each
  (`UpliftFactory.Polls.Vote`).

  The rules, as Keyfleet's polls have them, for people instead of Keys:

  1. **A poll is open for the 1 to 60 minutes its starter chose,** or until
     the starter ends it. It is never removed.
  2. **One vote per person.** Sending the same choice again answers the vote
     already there; a different choice is refused. Votes are never changed.
  3. **Nobody sees which way it leans until it closes.** While it is open only
     the number of votes shows; after, each choice's count. Nobody sees who
     voted for what, and each person sees their own vote.
  4. **A person starts a few a day at most** (`:poll` in `UpliftFactory.Limits`).
  """

  use Ash.Domain, extensions: [AshPhoenix]

  resources do
    resource UpliftFactory.Polls.Poll do
      define :list_polls, action: :list
      define :get_poll, action: :one, args: [:id], not_found_error?: false
      define :get_started_poll, action: :started_by_actor, args: [:id], not_found_error?: false
      define :start_poll, action: :start
      define :end_poll, action: :end
    end

    resource UpliftFactory.Polls.Vote do
      define :vote, action: :cast, args: [:poll_id]
    end
  end

  @doc """
  The topic every start and end is published on, after it commits:
  `%{event: "start" | "end", payload: Poll.summary(poll)}`.
  """
  def topic, do: "public:polls"

  @doc """
  The topic of one poll's votes, each published after it commits:
  `%{event: "vote", payload: %{id: poll_id, votes_cast: count}}`, never which way.
  """
  def topic(poll_id), do: "public:poll:#{poll_id}"

  @doc "Whether a poll still takes votes at `now`."
  def open?(poll, now \\ DateTime.utc_now()),
    do: is_nil(poll.ended_at) and DateTime.compare(poll.closes_at, now) == :gt
end
