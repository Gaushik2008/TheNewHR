import React from 'react';
import Editor from '@monaco-editor/react';
import './monaco';

const LANGUAGES: Record<string, string> = {
  python: 'python',
  javascript: 'javascript',
  java: 'java',
  c: 'c',
  cpp: 'cpp',
};

export default function CodeEditor({
  value,
  language,
  onChange,
}: {
  value: string;
  language?: string;
  onChange: (value: string) => void;
}) {
  return (
    <Editor
      height="300px"
      language={LANGUAGES[language || 'python'] || 'python'}
      theme="vs"
      value={value}
      onChange={(next) => onChange(next ?? '')}
      options={{
        minimap: { enabled: false },
        fontSize: 12.5,
        lineNumbers: 'on',
        scrollBeyondLastLine: false,
        automaticLayout: true,
        tabSize: 4,
        renderWhitespace: 'selection',
        ariaLabel: 'Code editor',
      }}
    />
  );
}
