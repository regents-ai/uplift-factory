defmodule UpliftFactory.Factory.Customer do
  @moduledoc """
  Who a project is for: the company, the person to contact there and their
  email, and, when the operator has one, the customer's account on the site
  (`account_id`, a UUID kept as given: nothing here looks it up).

  Kept on its project (`UpliftFactory.Factory.Project`) from when it is
  opened, and copied onto a package's record
  (`UpliftFactory.Factory.Artifact`, `:package`) when the package is built.
  None of it goes into the package itself.
  """

  use Ash.Resource, data_layer: :embedded

  attributes do
    attribute :company, :string, allow_nil?: false, public?: true
    attribute :contact_name, :string, allow_nil?: false, public?: true
    attribute :contact_email, :string, allow_nil?: false, public?: true
    attribute :account_id, :uuid, public?: true
  end

  validations do
    validate match(:contact_email, ~r/\A[^@\s]+@[^@\s]+\.[^@\s]+\z/),
      message: "Give an email address, such as name@example.com"
  end
end
