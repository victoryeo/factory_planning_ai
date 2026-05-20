'use client';

import { useState, useRef, useEffect } from 'react';
import { chatWithAssistant } from '../../services/api/assistantApi';

type Message = {
  id: string;
  text: string;
  sender: 'user' | 'assistant';
  timestamp: Date;
};

type AssistantProps = {
  onBack: () => void;
};

export default function CustomerAssistant({ onBack }: AssistantProps) {
  const [assistantMessages, setAssistantMessages] = useState<Message>(null);
  const [question, setQuestion] = useState<string>('');
  const [messages, setMessages] = useState<Message[]>([]);
  const [errorMessages, setErrorMessages] = useState<Message>(null);
  const [inputValue, setInputValue] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  useEffect(() => {
    if (messages.length > 0) {
      scrollToBottom();
    }
  }, [messages]);

  const formatAssistantText = (text: string) =>
    text
      .split(/\n\s*\n/)
      .map((paragraph) => paragraph.trim())
      .filter(Boolean);


  const handleSendMessage = async (e: React.FormEvent) => {
    e.preventDefault();
    // set error to null before sending a new message
    setErrorMessages(null);

    if (!inputValue.trim()) return;

    // Add user message
    const userMessage: Message = {
      id: Date.now().toString(),
      text: inputValue,
      sender: 'user',
      timestamp: new Date(),
    };

    setMessages((prev) => [...prev, userMessage]);
    setQuestion(inputValue)
    setInputValue('');
    setAssistantMessages(null)

    try {
      // Call the API to get assistant's response
      const response = await chatWithAssistant({
        message: inputValue,
        assistant_type: 'customer',
      });

      const assistantMessage: Message = {
        id: (Date.now() + 1).toString(),
        text: response.response,
        sender: 'assistant',
        timestamp: new Date(response.timestamp),
      };
      console.log(assistantMessage)

      setMessages((prev) => [...prev, assistantMessage]);
      setAssistantMessages(assistantMessage)

    } catch (error) {
      console.error('Error getting response from assistant:', String(error));
      
      // Show error message to user
      const errorMessage: Message = {
        id: (Date.now() + 1).toString(),
        text: String(error),
        sender: 'assistant',
        timestamp: new Date(),
      };
      console.error(errorMessage)
      setErrorMessages(errorMessage);
    }
  };

  return (
    <div className="flex flex-col h-[calc(100vh-128px)] max-h-[calc(100vh-128px)] w-full bg-gray-100 overflow-hidden">
      <div className="bg-gray-600 text-white p-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-3 min-w-0">
            <button
              onClick={onBack}
              className="p-2 rounded-full hover:bg-gray-700"
              aria-label="Back to menu"
            >
              ←
            </button>
            <h1 className="text-xl font-bold truncate">Customer Assistant</h1>
          </div>
          
        </div>
      </div>

      {/* Messages */}
      <div className="flex-1 min-h-0 overflow-y-auto p-4 space-y-4">
        
        <div className="h-full flex items-center justify-center">
          <div className="text-center text-gray-400">
            <p className="text-sm mt-1">Ask me anything about your order</p>
          </div>
        </div>
        
        <div ref={messagesEndRef} />
      </div>
      {/* Header */}
      <div className="p-6 border-b border-gray-200">
        <div className="flex items-center">
          <div>
            <p className="text-sm text-gray-500">How can I help you today?</p>
          </div>
        </div>
      </div>
      {/* Input */}
      <div className="p-4 border-t border-gray-200 bg-white">
        <form onSubmit={handleSendMessage} className="flex items-center gap-2">
          <div className="flex-1 relative">
            <input
              type="text"
              value={inputValue}
              onChange={(e) => setInputValue(e.target.value)}
              placeholder="Type your message..."
              className="w-full p-3 pr-12 border border-gray-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent"
            />
            <button
              type="submit"
              disabled={!inputValue.trim()}
              className={`absolute right-1 top-1/2 -translate-y-1/2 px-3 py-2 rounded-lg transition-colors flex items-center gap-1 ${inputValue.trim() ? 'text-white bg-blue-500 hover:bg-blue-600' : 'text-gray-400 bg-gray-100'}`}
              aria-label="Send message"
            >
              <span className="text-sm font-medium">Send</span>
            </button>
          </div>
        </form>
        {/* Assistant's Response */}
        {errorMessages && (
          <div className="mt-2 p-3 bg-gray-50 rounded-lg">
            <p className="text-gray-800">Error: {errorMessages.text}</p>
          </div>
        )}        
        {question && (
          <div className="mt-2 p-3 bg-gray-50 rounded-lg">
            <p className="text-gray-800">Question: {question}</p>
          </div>
        )}
        {assistantMessages && (
          <div className="w-full max-w-xl bg-white rounded-lg p-4 flex flex-col max-h-64 overflow-hidden">
            <div className="text-sm text-gray-500 mb-2">
              Answer
            </div>
            <div className="flex-1 min-h-0 overflow-y-auto pr-1">
              {formatAssistantText(assistantMessages.text).map((paragraph, index) => (
                <p 
                  key={`${assistantMessages.id}-${index}`} 
                  className="text-gray-800 whitespace-pre-wrap mb-3 last:mb-0"
                >
                  {paragraph}
                </p>
              ))}
            </div>
            <div className="mt-2 text-xs text-gray-500 shrink-0">
              - {assistantMessages.timestamp.toLocaleTimeString()}
            </div>
          </div>
        )}        
      </div>
    </div>
  );
}
