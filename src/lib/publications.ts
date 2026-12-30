import { getCollection, type CollectionEntry } from 'astro:content';

/**
 * The publications collection, or a build failure.
 *
 * When src/data/publications.yml cannot be parsed (a duplicate key, a bad
 * indent), Astro's file loader logs "[ERROR] [file-loader] Error reading data"
 * and carries on with an empty collection. The build then succeeds and
 * publishes a site with no publications on it. Every page that lists
 * publications goes through here so that case stops the build instead.
 */
export async function getPublications(): Promise<CollectionEntry<'publications'>[]> {
  const pubs = await getCollection('publications');
  if (pubs.length === 0) {
    throw new Error(
      'The publications collection is empty, which almost always means ' +
        'src/data/publications.yml failed to parse. Look for "[file-loader] Error reading ' +
        'data" earlier in the build log, or run: node -e "require(\'yaml\').parse(' +
        'require(\'fs\').readFileSync(\'src/data/publications.yml\', \'utf8\'))"',
    );
  }
  return pubs;
}
