defmodule Mix.Tasks.UpliftFactory.EmitProof do
  @shortdoc "Emits and verifies a signed techtree.model-climb.proof.v1alpha1 + catalog entry"

  @moduledoc """
  Emits (or re-verifies) a cryptographically signed RFC 8785
  `techtree.model-climb.proof.v1alpha1` proof document and a
  `techtree.experiments.v1` catalog entry from either a reported Model-Climb job
  or a standalone `model_climb.json` run summary file:

      mix uplift_factory.emit_proof <job_id> [--out <dir>] [--key <pem>] [--campaign "Campaign 8"]
      mix uplift_factory.emit_proof --from-run <model_climb.json> --out <dir> [--key <pem>] [--campaign "Campaign 8"]
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [line: 2, or_stop: 1]

  alias Mix.UpliftFactory.Command
  alias UpliftFactory.Actors.System, as: SystemActor
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Job, ModelClimbLocal, Package}
  alias UpliftFactory.Factory.Step.Run
  alias UpliftFactory.Runner.Uv

  @switches [from_run: :string, out: :string, key: :string, campaign: :string]
  @usage "Usage: mix uplift_factory.emit_proof (<job_id> | --from-run <run.json>) [--out <dir>] [--key <pem>] [--campaign <label>]"

  @impl Mix.Task
  def run(args) do
    case OptionParser.parse(args, strict: @switches) do
      {options, [job_id], []} ->
        emit_from_job(job_id, options)

      {options, [], []} ->
        case options[:from_run] do
          path when is_binary(path) -> emit_from_file(Path.expand(path), options)
          _other -> Mix.raise(@usage)
        end

      _otherwise ->
        Mix.raise(@usage)
    end
  end

  defp emit_from_job(job_id, options) do
    Command.start!()
    actor = %SystemActor{}

    job =
      job_id
      |> Factory.get_job(load: [:project, steps: :artifacts], actor: actor)
      |> or_stop()

    case job do
      %Job{state: :reported, project: %{kind: :model_climb} = project} ->
        final = Package.final_step(job)
        step_dir = Path.join(project.workspace, Run.folder(final))
        run_json = Path.join(step_dir, "model_climb.json")
        out_dir = Path.expand(options[:out] || step_dir)
        emit_from_file(run_json, Keyword.put(options, :out, out_dir))

      %Job{state: state, project: %{kind: kind}} ->
        Mix.raise(
          "Job #{job_id} is #{kind}/#{state}; only a reported model_climb job emits a proof."
        )
    end
  end

  defp emit_from_file(run_json, options) do
    unless File.regular?(run_json) do
      Mix.raise("Run summary file not found: #{run_json}")
    end

    out_dir = Path.expand(options[:out] || Path.dirname(run_json))
    File.mkdir_p!(out_dir)

    proof_out = Path.join(out_dir, "proof.model-climb.v1alpha1.json")
    catalog_out = Path.join(out_dir, "experiment.catalog-entry.json")
    key_path = Path.expand(options[:key] || Path.join(out_dir, "signer_ed25519.key.pem"))
    campaign = options[:campaign] || "Campaign 8"

    runner_dir = Uv.environment(ModelClimbLocal.tool())
    emit_script = Path.join(runner_dir, "emit_proof.py")
    verify_script = Path.join(runner_dir, "customer_model_climb_test.py")

    {emit_out, 0} =
      System.cmd(
        "uv",
        [
          "run",
          "--frozen",
          "--offline",
          "python",
          emit_script,
          "--run",
          run_json,
          "--key",
          key_path,
          "--proof-out",
          proof_out,
          "--catalog-out",
          catalog_out,
          "--campaign",
          campaign
        ],
        cd: runner_dir,
        stderr_to_stdout: true
      )

    {verify_out, 0} =
      System.cmd(
        "uv",
        ["run", "--frozen", "--offline", "python", verify_script, "--proof", proof_out],
        cd: runner_dir,
        stderr_to_stdout: true
      )

    emitted = Jason.decode!(emit_out)
    verified = Jason.decode!(verify_out)

    Mix.shell().info(
      Enum.join(
        [
          line("Proof", proof_out),
          line("Catalog", catalog_out),
          line("Report", emitted["report_digest"]),
          line("Payload", emitted["payload_digest"]),
          line("Signer", verified["signer_key_id"]),
          line("Verified", "yes (#{verified["outcome"]}, gate #{verified["release_gate"]})")
        ],
        "\n"
      )
    )
  end
end
