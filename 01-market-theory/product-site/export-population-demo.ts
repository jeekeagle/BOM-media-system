// Run with the original system's local tsx from the original-system directory.
import { writeFileSync } from 'node:fs';
import { MARKETING_EXAMPLES } from '../YXL/original-system/src/lib/marketing-examples';
import { buildMarketingExample } from '../YXL/original-system/src/lib/seed-marketing-examples';
import type { Answer } from '../YXL/original-system/src/lib/types';

function displayAnswer(answer: Answer) {
  switch (answer.kind) {
    case 'single': return answer.value;
    case 'multiple': return answer.values.join('、');
    case 'scale': return `${answer.score} / 5`;
    case 'text': return answer.text;
    default: throw new Error('Unexpected answer type in marketing example');
  }
}

const cases = MARKETING_EXAMPLES.map((example, index) => {
  const seed = buildMarketingExample(example, index);
  const questions = seed.questions.map(({ title }) => title);
  return {
    key: example.key,
    title: example.title,
    questions,
    people: seed.agents.map(({ id, name, profile }) => {
      const history = seed.histories.find(({ story }) => story.agent_id === id);
      return {
        name,
        attributes: profile.attributes,
        answers: seed.responses.filter(({ agent_id }) => agent_id === id).map(({ answer }) => displayAnswer(answer)),
        ...(history && { history: {
          events: history.events.map(({ year, event_description }) => ({ year, description: event_description })),
          belief: history.cognition.beliefs[0].content,
        } }),
      };
    }),
  };
});

writeFileSync(new URL('./population/marketing-examples.json', import.meta.url), `${JSON.stringify(cases)}\n`);
