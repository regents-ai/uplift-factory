defmodule UpliftFactory.Chat do
  @moduledoc """
  Chat with an assistant, as `mix ash_ai.gen.chat` generates it: each person's
  conversations and their messages, the job that writes each reply and the one
  that names a conversation, and the tools the assistant may call.
  """

  use Ash.Domain, otp_app: :uplift_factory, extensions: [AshAi, AshPhoenix]

  resources do
    resource UpliftFactory.Chat.Conversation do
      define :create_conversation, action: :create
      define :get_conversation, action: :read, get_by: [:id]
      define :my_conversations
    end

    resource UpliftFactory.Chat.Message do
      define :message_history,
        action: :for_conversation,
        args: [:conversation_id],
        default_options: [query: [sort: [inserted_at: :desc]]]

      define :create_message, action: :create
      define :get_earlier_message, action: :earlier_send, args: [:id], not_found_error?: false
    end
  end

  tools do
    tool :chat_list_conversations, UpliftFactory.Chat.Conversation, :my_conversations do
      description "List chat conversations visible to the current actor."
    end

    tool :chat_message_history, UpliftFactory.Chat.Message, :for_conversation do
      description "Read chat messages for a conversation_id."
    end
  end
end
