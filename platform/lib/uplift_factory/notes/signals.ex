defmodule UpliftFactory.Notes.Signals do
  @moduledoc """
  What notes tell the rest of the site, as Ash signals. Each but
  `:note_committed` is emitted in the save's own transaction, so a listener with
  the default delivery commits or rolls back with it, and a job delivery's job
  is queued only if the save commits.

    * `:note_created`: a note was written; `changed_by_agent_id` names the agent
      that wrote it for its person, if one did. Points offers an agent's note to
      Regent Points (`UpliftFactory.Points.Award`).
    * `:note_saved`: a note was created or edited while the server can ask Jev.
      A job creates a label question for it once the save has committed
      (`UpliftFactory.Notes.Decision`).
    * `:note_committed`: a note was created and its transaction has committed.
      Ash emits it only for a create that succeeded, and nothing listens: the
      visit log writes the template's value step, `note_created`, from Ash's
      telemetry for it (`UpliftFactoryWeb.VisitLog.Events`).
  """

  use Ash.Signals

  signals do
    signal :note_created do
      argument :note_id, :uuid, allow_nil?: false
      argument :changed_by_agent_id, :uuid
    end

    signal :note_saved do
      argument :note_id, :uuid, allow_nil?: false
    end

    signal :note_committed do
      phase :after_transaction
      argument :note_id, :uuid, allow_nil?: false
    end
  end
end
